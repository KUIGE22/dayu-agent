-- 用原事件、结算效果、账本和回执写入函数生成合成已提交赢家。
-- 供原 O15 终态分支回读。原 O15 首次调用及历史验证器由另一个用例验证回滚。
CREATE FUNCTION dayu_platform._fixture_o15_commit_winner(p_tenant uuid, p_obligation uuid)
RETURNS json
LANGUAGE plpgsql VOLATILE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
SET TimeZone = 'UTC'
AS $$
DECLARE
    ob shadow_settlement_obligations;
    due shadow_settlement_obligations;
    after_ob shadow_settlement_obligations;
    pf shadow_portfolios;
    lot shadow_position_lots;
    cp unit_arm_continuation_checkpoints;
    kh settlement_knowledge_heads;
    prev shadow_settlement_obligation_events;
    t timestamptz;
    due_edge record;
    settled_edge record;
    plan record;
    applied record;
    receipt shadow_projection_receipts;
    actual_transactions shadow_ledger_transactions[];
BEGIN
    SELECT x.* INTO STRICT ob FROM shadow_settlement_obligations x
    WHERE x.tenant_id = p_tenant AND x.obligation_id = p_obligation;
    SELECT x.* INTO STRICT cp FROM unit_arm_continuation_checkpoints x
    WHERE x.tenant_id = ob.tenant_id AND x.portfolio_id = ob.portfolio_id
      AND x.unit_id = ob.unit_id AND x.execution_window_id = ob.execution_window_id FOR UPDATE;
    SELECT x.* INTO STRICT kh FROM settlement_knowledge_heads x
    WHERE x.tenant_id = ob.tenant_id AND x.experiment_id = ob.experiment_id FOR UPDATE;
    SELECT x.* INTO STRICT ob FROM shadow_settlement_obligations x
    WHERE x.tenant_id = p_tenant AND x.obligation_id = p_obligation FOR UPDATE;
    SELECT x.* INTO STRICT pf FROM shadow_portfolios x
    WHERE x.tenant_id = ob.tenant_id AND x.portfolio_id = ob.portfolio_id
      AND x.portfolio_version = ob.portfolio_version FOR UPDATE;
    SELECT x.* INTO STRICT lot FROM shadow_position_lots x
    WHERE x.tenant_id = ob.tenant_id AND x.lot_id = ob.lot_id FOR UPDATE;
    SELECT x.* INTO STRICT prev FROM shadow_settlement_obligation_events x
    WHERE x.tenant_id = ob.tenant_id AND x.obligation_id = ob.obligation_id
    ORDER BY x.event_ordinal DESC LIMIT 1 FOR UPDATE;

    t := pg_catalog.clock_timestamp();
    due := ob;
    due.economic_state := 'DUE';
    due.row_version := ob.row_version + 1;
    due.continuation_sha256 := _normal_settlement_q021_hash_v1_internal(due);
    SELECT * INTO STRICT due_edge FROM _normal_settlement_append_event_v2_internal(
        ob, due, prev, kh, NULL::execution_effect_bundles, 'DUE', t
    );
    SELECT * INTO STRICT plan FROM _normal_settlement_effect_plan_v2_internal(
        due_edge.obligation_after, due_edge.event_after, lot, cp, pf, t, 2
    );
    SELECT * INTO STRICT applied FROM _normal_settlement_effect_v1_internal(
        due_edge.obligation_after, due_edge.event_after, lot, cp, pf, t, 2,
        plan.effect_bundle, plan.ledger_transaction, plan.ledger_postings, plan.authority,
        plan.lot_after, plan.checkpoint_after, plan.business_bytes
    );
    after_ob := _normal_settlement_plan_q021_v1_internal(due_edge.obligation_after, applied.effect_bundle, t);
    SELECT * INTO STRICT settled_edge FROM _normal_settlement_append_event_v2_internal(
        due_edge.obligation_after, after_ob, due_edge.event_after, due_edge.head_after,
        applied.effect_bundle, 'SETTLED', t
    );
    actual_transactions := _post_ledger_transaction_v1_internal(
        ARRAY[applied.ledger_transaction], applied.ledger_postings
    );
    receipt := _append_shadow_projection_receipt_v1_internal(
        ob.tenant_id, ob.portfolio_id, ob.portfolio_version, 'LOT', ob.lot_id,
        (applied.authority).economic_operation_key_sha256, 'SETTLEMENT', applied.business_bytes, t
    );
    UPDATE shadow_portfolios x SET
        head_economic_commit_ordinal = (applied.authority).economic_commit_ordinal,
        head_economic_manifest_root_sha256 = (applied.authority).economic_manifest_root_sha256,
        head_economic_commit_sha256 = (applied.authority).economic_commit_sha256,
        row_version = x.row_version + 1
    WHERE x.tenant_id = pf.tenant_id AND x.portfolio_id = pf.portfolio_id
      AND x.portfolio_version = pf.portfolio_version AND x IS NOT DISTINCT FROM pf;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'fixture settlement portfolio CAS failed';
    END IF;

    RETURN json_build_object(
        'operation_observed_at', t,
        'current_obligation', settled_edge.obligation_after,
        'operation_event', settled_edge.event_after,
        'effect_bundle', applied.effect_bundle,
        'knowledge_commit', settled_edge.commit_after,
        'authority', applied.authority,
        'created_events', ARRAY[due_edge.event_after, settled_edge.event_after],
        'created_knowledge_commits', ARRAY[due_edge.commit_after, settled_edge.commit_after],
        'ledger_transaction', actual_transactions[1],
        'ledger_postings', applied.ledger_postings,
        'lot_receipt', receipt
    );
END;
$$;
ALTER FUNCTION dayu_platform._fixture_o15_commit_winner(uuid, uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._fixture_o15_commit_winner(uuid, uuid) FROM PUBLIC;
