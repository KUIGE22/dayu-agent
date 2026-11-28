-- 首笔零费完整 BUY 的独立候选执行阶段，复用既有 ADMISSION 及 O14/O15/O44。
GRANT INSERT ON dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,
    dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
-- 原 G04 reservation basis 完整读取 Q22/Q12，补其精确列权限。
GRANT SELECT (input_fingerprint,baseline_input_artifact_id,baseline_input_artifact_version,
    baseline_input_artifact_content_sha256,baseline_input_schema_name,baseline_input_schema_version,
    baseline_input_artifact_state,row_version,created_at,sealed_at)
ON dayu_platform.baseline_allocation_batches TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
GRANT UPDATE (balance_minor) ON dayu_platform.shadow_cash_accounts TO dayu_platform_function_owner;
GRANT UPDATE (filled_amount,released_amount,remaining_amount,state,closed_at,projection_sha256,
    last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,last_unit_id,last_unit_version,
    last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,last_effect_kind,last_effect_ordinal,
    last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
ON dayu_platform.shadow_reservations TO dayu_platform_function_owner;

CREATE TABLE dayu_shadow_execution.buy_fill_replay_v1 (
    tenant_id uuid NOT NULL,request_id uuid NOT NULL,request_record_sha256 char(64) NOT NULL,
    operation_bytes bytea NOT NULL,economic_anchor dayu_platform.shadow_projection_receipts NOT NULL,
    lot_observation dayu_platform.shadow_projection_receipts NOT NULL,
    order_event dayu_platform.shadow_order_events NOT NULL,
    obligation_created dayu_platform.shadow_settlement_obligation_events NOT NULL,
    result dayu_shadow_execution.shadow_commit_result_v1 NOT NULL,
    PRIMARY KEY (tenant_id,request_id),
    FOREIGN KEY (tenant_id,request_id) REFERENCES dayu_shadow_execution.buy_admission_replay_v1(tenant_id,request_id)
);
ALTER TABLE dayu_shadow_execution.buy_fill_replay_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.buy_fill_replay_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY fill_replay_read ON dayu_shadow_execution.buy_fill_replay_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY fill_replay_insert ON dayu_shadow_execution.buy_fill_replay_v1 FOR INSERT TO dayu_platform_function_owner
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_shadow_execution.buy_fill_replay_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_shadow_execution.buy_fill_replay_v1 TO dayu_platform_function_owner;
CREATE TRIGGER fill_replay_no_change BEFORE UPDATE OR DELETE ON dayu_shadow_execution.buy_fill_replay_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER fill_replay_no_truncate BEFORE TRUNCATE ON dayu_shadow_execution.buy_fill_replay_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.buy_fill_replay_v1 ENABLE ALWAYS TRIGGER fill_replay_no_change;
ALTER TABLE dayu_shadow_execution.buy_fill_replay_v1 ENABLE ALWAYS TRIGGER fill_replay_no_truncate;

CREATE FUNCTION dayu_shadow_execution._verify_buy_fill_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles
) RETURNS dayu_platform.shadow_ledger_transactions[]
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    txs dayu_platform.shadow_ledger_transactions[];
    posts dayu_platform.shadow_ledger_postings[];
    one_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    one_posts dayu_platform.shadow_ledger_postings[];
    roles constant text[]:=ARRAY['FILL_CASH_BUY','FILL_POSITION_BUY','T1_CREATE'];
BEGIN
    SELECT pg_catalog.array_agg(t ORDER BY t.economic_transaction_ordinal) INTO txs
    FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
        = (p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256);
    SELECT pg_catalog.array_agg(p ORDER BY t.economic_transaction_ordinal,p.posting_ordinal) INTO posts
    FROM pg_catalog.unnest(txs) t JOIN dayu_platform.shadow_ledger_postings p
    USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
    IF pg_catalog.cardinality(txs) IS DISTINCT FROM 3 OR pg_catalog.cardinality(posts) IS DISTINCT FROM 6 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_LEDGER_INVALID';
    END IF;
    FOREACH one_tx IN ARRAY txs LOOP
        SELECT pg_catalog.array_agg(p ORDER BY p.posting_ordinal) INTO one_posts FROM pg_catalog.unnest(posts) p
        WHERE p.ledger_transaction_id=one_tx.ledger_transaction_id AND p.transaction_version=one_tx.transaction_version;
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(
            one_tx,'FILL',roles[one_tx.economic_transaction_ordinal+1],one_posts);
        PERFORM dayu_platform._ledger_original_relations_v2(one_tx.tenant_id,one_tx.ledger_transaction_id,one_tx.transaction_version);
    END LOOP;
    PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(
        p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,txs,posts);
    PERFORM dayu_platform._ledger_effect_plan_v2(
        p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    RETURN txs;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._execute_locked_buy_fill_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    admitted dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
    retained dayu_shadow_execution.buy_fill_replay_v1%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    shell dayu_platform.execution_effect_bundles%ROWTYPE;
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    portfolio_old dayu_platform.shadow_portfolios%ROWTYPE;
    portfolio_expected dayu_platform.shadow_portfolios%ROWTYPE;
    portfolio_after dayu_platform.shadow_portfolios%ROWTYPE;
    cash_old dayu_platform.shadow_cash_accounts%ROWTYPE;
    cash_after dayu_platform.shadow_cash_accounts%ROWTYPE;
    cash_read dayu_platform.shadow_cash_accounts%ROWTYPE;
    reservation_old dayu_platform.shadow_reservations%ROWTYPE;
    reservation_after dayu_platform.shadow_reservations%ROWTYPE;
    reservation_read dayu_platform.shadow_reservations%ROWTYPE;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    fill_row dayu_platform.shadow_fills%ROWTYPE;
    fee_row dayu_platform.shadow_fee_accruals%ROWTYPE;
    lot_row dayu_platform.shadow_position_lots%ROWTYPE;
    obligation dayu_platform.shadow_settlement_obligations%ROWTYPE;
    obligation_created dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    order_old dayu_platform.shadow_orders%ROWTYPE;
    order_events dayu_platform.shadow_order_events[];
    order_event dayu_platform.shadow_order_events%ROWTYPE;
    lot_read dayu_platform.shadow_position_lots[];
    txs dayu_platform.shadow_ledger_transactions[];
    posts dayu_platform.shadow_ledger_postings[];
    posted dayu_platform.shadow_ledger_transactions[];
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    result dayu_shadow_execution.shadow_commit_result_v1;
    plan record;
    leaves record;
    ledger record;
    detached record;
    actual_t1 record;
    children record;
    population record;
    slot record;
    manifest bytea;
    invalid constant text:='SHADOW_BUY_FILL_WRITE_INVALID';
BEGIN
    q:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    admitted:=dayu_shadow_execution._read_buy_admission_replay_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF admitted.request_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_INITIAL_BUY_ADMISSION_REQUIRED';
    END IF;

    SELECT r.* INTO retained FROM dayu_shadow_execution.buy_fill_replay_v1 r
    WHERE (r.tenant_id,r.request_id)=(p_tenant,p_request);
    IF FOUND THEN
        result:=retained.result;
        SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
            = (p_tenant,(result.effects[1]).effect_id,(result.effects[1]).effect_version);
        IF retained.request_record_sha256 IS DISTINCT FROM q.request_record_sha256
           OR pg_catalog.cardinality(result.effects) IS DISTINCT FROM 1
           OR effect.effect_kind IS DISTINCT FROM 'FILL'
           OR (result.effects[1]).effect_sha256 IS DISTINCT FROM effect.effect_bundle_sha256
           OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
                'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
           OR effect.effect_key_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
                'DAYU_INITIAL_BUY_FILL_OPERATION_KEY_V1',retained.operation_bytes) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT x.* INTO STRICT order_event FROM dayu_platform.shadow_order_events x
        WHERE (x.tenant_id,x.order_id,x.order_version,x.event_ordinal)
            = (p_tenant,(retained.order_event).order_id,(retained.order_event).order_version,
               (retained.order_event).event_ordinal);
        SELECT x.* INTO STRICT obligation_created FROM dayu_platform.shadow_settlement_obligation_events x
        JOIN dayu_platform.settlement_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
              k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.obligation_id,
              k.obligation_event_ordinal,k.obligation_event_sha256)
           = (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal,
              x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256,x.obligation_id,x.event_ordinal,x.event_sha256)
        WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)
            = (p_tenant,(retained.obligation_created).obligation_id,0);
        IF order_event IS DISTINCT FROM retained.order_event OR order_event.event_sha256 IS DISTINCT FROM
               dayu_platform._economic_hash_v1_internal('DAYU_FILL_ORDER_EVENT_V1',order_event.event_bytes)
           OR obligation_created IS DISTINCT FROM retained.obligation_created THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(p_tenant,
            obligation_created.experiment_id,obligation_created.experiment_version,obligation_created.experiment_config_sha256);
        SELECT x.* INTO STRICT observation FROM dayu_platform.shadow_projection_receipts x
        WHERE (x.tenant_id,x.projection_receipt_id,x.projection_receipt_version)
            = (p_tenant,(retained.lot_observation).projection_receipt_id,(retained.lot_observation).projection_receipt_version);
        SELECT x.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts x
        WHERE (x.tenant_id,x.projection_receipt_id,x.projection_receipt_version)
            = (p_tenant,(retained.economic_anchor).projection_receipt_id,(retained.economic_anchor).projection_receipt_version);
        IF anchor IS DISTINCT FROM retained.economic_anchor OR observation IS DISTINCT FROM retained.lot_observation
           OR anchor IS DISTINCT FROM dayu_platform._append_shadow_projection_receipt_v1_internal(
                p_tenant,effect.portfolio_id,effect.portfolio_version,'ECONOMIC_COMMIT',NULL,effect.effect_key_sha256,
                'FILL',retained.operation_bytes,effect.created_at)
           OR observation IS DISTINCT FROM dayu_platform._append_shadow_projection_receipt_v1_internal(
                p_tenant,effect.portfolio_id,effect.portfolio_version,'LOT',observation.lot_id,effect.effect_key_sha256,
                'FILL',retained.operation_bytes,effect.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        posted:=dayu_shadow_execution._verify_buy_fill_ledger_v1(effect);
        IF ARRAY(SELECT ROW(t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
                    t.economic_commit_ordinal,t.economic_transaction_ordinal)::dayu_shadow_execution.ledger_transaction_ref_v1
                    FROM pg_catalog.unnest(posted) t ORDER BY t.economic_transaction_ordinal)
           IS DISTINCT FROM result.transactions THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_shadow_execution._validate_commit_v1(q,result);
        PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
        result.replayed:=true;
        RETURN result;
    END IF;

    SELECT * INTO STRICT population FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    SELECT s.decision_slot_id,s.execution_window_id INTO STRICT slot FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
           s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
        = ((population.line).tenant_id,(population.line).experiment_id,(population.line).experiment_version,
           (population.line).experiment_config_sha256,(population.line).decision_batch_id,(population.line).decision_batch_version,
           (population.line).decision_batch_sha256,(population.line).unit_id,(population.line).unit_version,
           (population.line).unit_sha256,(population.line).candidate_id,(population.line).security_id,
           (population.line).arm_id,(population.line).arm_code);
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||slot.decision_slot_id::text||':'||slot.execution_window_id::text,0));
    SELECT (c.checkpoint).* INTO STRICT checkpoint FROM dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
        population.line,population.risk,slot.execution_window_id) c;
    PERFORM dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
        p_tenant,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256);
    SELECT * INTO STRICT plan FROM dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    shell:=plan.effect_shell;
    portfolio_old:=plan.portfolio_before;
    cash_old:=plan.cash_before;
    cash_after:=(plan.cash_after_markers)[1];
    reservation_old:=plan.reservation_before;
    reservation_after:=plan.reservation_after_marker;
    order_old:=plan.order_before;
    SELECT pg_catalog.array_agg(o ORDER BY o.event_ordinal) INTO order_events FROM dayu_platform.shadow_order_events o
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_tenant,order_old.order_id,order_old.order_version);
    SELECT m.* INTO STRICT member FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id,m.membership_ordinal)=(p_tenant,order_old.admission_id,0);

    SELECT * INTO STRICT children FROM dayu_shadow_execution._plan_buy_fill_transition_children_v1(
        shell,order_old,order_events,checkpoint,plan.fill_leaf);
    SELECT * INTO STRICT ledger FROM dayu_shadow_execution._plan_buy_fill_ledger_v1(
        shell,plan.fill_leaf,plan.lot_leaf,reservation_old);
    SELECT * INTO STRICT detached FROM dayu_shadow_execution._plan_buy_fill_t1_detached_v1(shell,plan.fill_leaf,plan.lot_leaf);
    txs:=ledger.transaction_rows||ARRAY[detached.t1_transaction::dayu_platform.shadow_ledger_transactions];
    posts:=ledger.posting_rows||detached.t1_postings;
    manifest:=dayu_shadow_execution._build_buy_fill_child_manifest_v1(shell,plan.fill_leaf,plan.fee_leaf,plan.lot_leaf,
        detached.obligation_id,member,reservation_old,reservation_after,cash_old,cash_after,
        children.order_event_child,children.checkpoint_child,txs,posts,
        (ledger.transaction_plan::jsonb||pg_catalog.jsonb_build_array(detached.t1_plan))::json);
    effect:=shell;
    effect.child_manifest_bytes:=manifest;
    effect.child_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_CHILD_MANIFEST_V2',manifest);
    effect.effect_bundle_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
        pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'));

    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    anchor:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,'ECONOMIC_COMMIT',NULL,
        effect.effect_key_sha256,'FILL',plan.operation_bytes,effect.created_at);
    IF anchor IS DISTINCT FROM plan.economic_anchor THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_platform.execution_effect_bundles SELECT (effect).*;
    SELECT * INTO STRICT leaves FROM dayu_shadow_execution._bind_buy_fill_native_leaves_v1(
        effect,plan.fill_leaf,plan.fee_leaf,plan.lot_leaf);
    fill_row:=leaves.fill_row;
    fee_row:=leaves.fee_row;
    lot_row:=leaves.lot_row;
    INSERT INTO dayu_platform.shadow_fills SELECT (fill_row).*;
    INSERT INTO dayu_platform.shadow_fee_accruals SELECT (fee_row).*;
    INSERT INTO dayu_platform.shadow_position_lots SELECT (lot_row).*;
    observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,'LOT',lot_row.lot_id,
        effect.effect_key_sha256,'FILL',plan.operation_bytes,effect.created_at);
    SELECT * INTO STRICT actual_t1 FROM dayu_shadow_execution._bind_buy_fill_t1_detached_v1(
        p_request,shell,plan.fill_leaf,plan.lot_leaf,effect,fill_row,lot_row,observation);
    tx:=actual_t1.t1_transaction;
    IF dayu_shadow_execution._stage_o14_buy_t1_parent_v1(p_request,tx,actual_t1.t1_postings)
       IS DISTINCT FROM tx THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    obligation:=dayu_shadow_execution._create_o15_buy_t1_obligation_v1(actual_t1.obligation,actual_t1.t1_postings);
    SELECT (x.order_event).* INTO STRICT order_event FROM dayu_shadow_execution._write_buy_fill_order_v1(
        effect,order_old,order_events,fill_row) x;
    checkpoint:=dayu_shadow_execution._advance_buy_fill_checkpoint_v1(effect,checkpoint,fill_row,obligation);
    SELECT x.* INTO STRICT obligation_created FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(p_tenant,obligation.obligation_id,0);

    cash_after.last_effect_bundle_sha256:=effect.effect_bundle_sha256;
    cash_after.projection_sha256:=dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(cash_after);
    UPDATE dayu_platform.shadow_cash_accounts c SET
        balance_minor=cash_after.balance_minor,reserved_minor=cash_after.reserved_minor,ledger_cursor=cash_after.ledger_cursor,
        row_version=cash_after.row_version,projection_sha256=cash_after.projection_sha256,
        last_decision_batch_id=cash_after.last_decision_batch_id,last_decision_batch_version=cash_after.last_decision_batch_version,
        last_decision_batch_sha256=cash_after.last_decision_batch_sha256,last_unit_id=cash_after.last_unit_id,
        last_unit_version=cash_after.last_unit_version,last_unit_sha256=cash_after.last_unit_sha256,
        last_candidate_id=cash_after.last_candidate_id,last_security_id=cash_after.last_security_id,
        last_execution_window_id=cash_after.last_execution_window_id,last_effect_kind=cash_after.last_effect_kind,
        last_effect_ordinal=cash_after.last_effect_ordinal,last_effect_bundle_id=cash_after.last_effect_bundle_id,
        last_effect_bundle_version=cash_after.last_effect_bundle_version,last_effect_bundle_sha256=cash_after.last_effect_bundle_sha256
    WHERE (c.tenant_id,c.cash_account_id)=(p_tenant,cash_old.cash_account_id) AND c IS NOT DISTINCT FROM cash_old
    RETURNING c.* INTO STRICT cash_read;
    reservation_after.last_effect_bundle_sha256:=effect.effect_bundle_sha256;
    reservation_after.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_FILL_RESERVATION_FULL_PROJECTION_V1',
        pg_catalog.convert_to(dayu_platform._economic_q018_hash_json_v1_internal(reservation_after),'UTF8'));
    UPDATE dayu_platform.shadow_reservations r SET
        filled_amount=reservation_after.filled_amount,released_amount=reservation_after.released_amount,
        remaining_amount=reservation_after.remaining_amount,state=reservation_after.state,closed_at=reservation_after.closed_at,
        row_version=reservation_after.row_version,projection_sha256=reservation_after.projection_sha256,
        last_decision_batch_id=reservation_after.last_decision_batch_id,last_decision_batch_version=reservation_after.last_decision_batch_version,
        last_decision_batch_sha256=reservation_after.last_decision_batch_sha256,last_unit_id=reservation_after.last_unit_id,
        last_unit_version=reservation_after.last_unit_version,last_unit_sha256=reservation_after.last_unit_sha256,
        last_candidate_id=reservation_after.last_candidate_id,last_security_id=reservation_after.last_security_id,
        last_execution_window_id=reservation_after.last_execution_window_id,last_effect_kind=reservation_after.last_effect_kind,
        last_effect_ordinal=reservation_after.last_effect_ordinal,last_effect_bundle_id=reservation_after.last_effect_bundle_id,
        last_effect_bundle_version=reservation_after.last_effect_bundle_version,
        last_effect_bundle_sha256=reservation_after.last_effect_bundle_sha256
    WHERE (r.tenant_id,r.reservation_id)=(p_tenant,reservation_old.reservation_id) AND r IS NOT DISTINCT FROM reservation_old
    RETURNING r.* INTO STRICT reservation_read;
    SELECT pg_catalog.array_agg(l ORDER BY l.tenant_id,l.lot_id) INTO lot_read FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        = (p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,portfolio_old.portfolio_sha256);
    IF cash_read IS DISTINCT FROM cash_after OR reservation_read IS DISTINCT FROM reservation_after
       OR lot_read IS DISTINCT FROM ARRAY(SELECT CASE WHEN l.lot_id=lot_row.lot_id THEN lot_row ELSE l END
                       FROM pg_catalog.unnest(plan.lots_after_markers::dayu_platform.shadow_position_lots[]) l
                       ORDER BY l.tenant_id,l.lot_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    txs:=ARRAY(SELECT pg_catalog.jsonb_populate_record(t,pg_catalog.jsonb_build_object(
                    'effect_effect_bundle_sha256',effect.effect_bundle_sha256))
                FROM pg_catalog.unnest(ledger.transaction_rows::dayu_platform.shadow_ledger_transactions[]) t
                ORDER BY t.economic_transaction_ordinal)||ARRAY[tx];
    posts:=ledger.posting_rows||actual_t1.t1_postings;
    IF dayu_platform._post_ledger_transaction_v1_internal(txs,posts) IS DISTINCT FROM txs
       OR dayu_shadow_execution._verify_buy_fill_ledger_v1(effect) IS DISTINCT FROM txs THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    result:=dayu_shadow_execution._buy_admission_execution_result_v1(q,effect,txs[1]);
    result.transactions:=ARRAY(SELECT ROW(t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
        t.economic_commit_ordinal,t.economic_transaction_ordinal)::dayu_shadow_execution.ledger_transaction_ref_v1
        FROM pg_catalog.unnest(txs) t ORDER BY t.economic_transaction_ordinal);
    result.result_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',q.tenant_id,'request_id',q.request_id,
        'job_run_id',q.job_run_id,'proposal_id',q.proposal_id,'proposal_version',q.proposal_version,'proposal_sha256',q.proposal_sha256,
        'effects',pg_catalog.array_to_json(result.effects),'transactions',pg_catalog.array_to_json(result.transactions)),1);
    result.result_sha256:=pg_catalog.encode(pg_catalog.sha256(result.result_bytes),'hex');
    PERFORM dayu_shadow_execution._validate_commit_v1(q,result);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    portfolio_expected:=portfolio_old;
    portfolio_expected.head_economic_commit_ordinal:=anchor.economic_commit_ordinal;
    portfolio_expected.head_economic_manifest_root_sha256:=anchor.economic_manifest_root_sha256;
    portfolio_expected.head_economic_commit_sha256:=anchor.economic_commit_sha256;
    portfolio_expected.row_version:=portfolio_old.row_version+1;
    UPDATE dayu_platform.shadow_portfolios p SET
        head_economic_commit_ordinal=portfolio_expected.head_economic_commit_ordinal,
        head_economic_manifest_root_sha256=portfolio_expected.head_economic_manifest_root_sha256,
        head_economic_commit_sha256=portfolio_expected.head_economic_commit_sha256,row_version=portfolio_expected.row_version
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version)
      AND p IS NOT DISTINCT FROM portfolio_old RETURNING p.* INTO STRICT portfolio_after;
    IF portfolio_after IS DISTINCT FROM portfolio_expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_shadow_execution.buy_fill_replay_v1 VALUES
        (p_tenant,p_request,q.request_record_sha256,plan.operation_bytes,anchor,observation,order_event,obligation_created,result);
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._execute_locked_buy_fill_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._execute_locked_buy_fill_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
