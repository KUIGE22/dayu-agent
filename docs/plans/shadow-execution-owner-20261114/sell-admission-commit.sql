-- 私有 SELL 准入事务。认证执行 owner 提供原请求和市场证明的锁定身份。
-- Q44 挂单与预留同事务提交。实际卖出成交由后续独立效果处理。
CREATE TABLE dayu_shadow_execution.sell_admission_replay_v1 (
    tenant_id uuid NOT NULL,
    operation_key_sha256 char(64) NOT NULL CHECK (operation_key_sha256 COLLATE "C"~'^[0-9a-f]{64}$'),
    request_sha256 char(64) NOT NULL CHECK (request_sha256 COLLATE "C"~'^[0-9a-f]{64}$'),
    pre_e_bytes bytea NOT NULL,
    effect_id uuid NOT NULL,
    effect_version bigint NOT NULL CHECK (effect_version=1),
    effect_sha256 char(64) NOT NULL,
    admission_id uuid NOT NULL,
    lot_id uuid NOT NULL,
    PRIMARY KEY (tenant_id,operation_key_sha256),
    FOREIGN KEY (tenant_id,effect_id,effect_version,effect_sha256)
        REFERENCES dayu_platform.execution_effect_bundles
            (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
);
ALTER TABLE dayu_shadow_execution.sell_admission_replay_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_admission_replay_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_admission_replay_owner ON dayu_shadow_execution.sell_admission_replay_v1
    TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.sell_admission_replay_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT,INSERT ON dayu_shadow_execution.sell_admission_replay_v1 TO dayu_platform_function_owner;
CREATE TRIGGER sell_admission_replay_v1_no_change
    BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_admission_replay_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER sell_admission_replay_v1_no_truncate
    BEFORE TRUNCATE ON dayu_shadow_execution.sell_admission_replay_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_admission_replay_v1 ENABLE ALWAYS TRIGGER sell_admission_replay_v1_no_change;
ALTER TABLE dayu_shadow_execution.sell_admission_replay_v1 ENABLE ALWAYS TRIGGER sell_admission_replay_v1_no_truncate;

CREATE FUNCTION dayu_shadow_execution._sell_admission_operation_key_v1(
    p_risk dayu_platform.risk_verdicts,p_window uuid
) RETURNS character
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_ADMISSION_OPERATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            p_risk.tenant_id,p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
            p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256,
            p_risk.decision_batch_id,p_risk.decision_batch_version,p_risk.decision_batch_sha256,
            p_risk.security_id,p_window,'ADMISSION',0),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._read_sell_admission_commit_v1(
    p_replay dayu_shadow_execution.sell_admission_replay_v1
) RETURNS TABLE(
    effect dayu_platform.execution_effect_bundles,admission dayu_platform.shadow_admission_receipts,
    order_row dayu_platform.shadow_orders,transactions dayu_platform.shadow_ledger_transactions[]
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    observed_lot dayu_platform.shadow_projection_receipts%ROWTYPE;
    observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    actual_order dayu_platform.shadow_orders%ROWTYPE;
    expected_order record;
    events dayu_platform.shadow_order_events[];
    posts dayu_platform.shadow_ledger_postings[];
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    plan json;
    member_count integer:=0;
    invalid constant text:='SHADOW_SELL_ADMISSION_READBACK_INVALID';
BEGIN
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_key_sha256)
        =(p_replay.tenant_id,p_replay.effect_id,p_replay.effect_version,p_replay.effect_sha256,p_replay.operation_key_sha256);
    SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts a
    WHERE (a.tenant_id,a.admission_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
        =(p_replay.tenant_id,p_replay.admission_id,p_replay.effect_id,p_replay.effect_version,p_replay.effect_sha256);
    IF (admission.side,admission.expected_reservation_member_count,effect.effect_kind)
        IS DISTINCT FROM ('SELL',2,'ADMISSION')
       OR (convert_from(p_replay.pre_e_bytes,'UTF8')::jsonb->>1)::character(64)
          IS DISTINCT FROM p_replay.request_sha256
       OR admission.admission_fingerprint IS DISTINCT FROM dayu_shadow_execution._buy_admission_receipt_hash_v1(admission)
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
       OR effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.subject_kind,a.economic_operation_key_sha256,
           a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
        =(effect.tenant_id,effect.portfolio_id,effect.portfolio_version,'ECONOMIC_COMMIT',effect.effect_key_sha256,
          effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256);
    IF dayu_platform._append_shadow_projection_receipt_v1_internal(effect.tenant_id,effect.portfolio_id,
        effect.portfolio_version,'ECONOMIC_COMMIT',NULL,effect.effect_key_sha256,'ADMISSION',p_replay.pre_e_bytes,
        effect.created_at) IS DISTINCT FROM anchor THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT observed_lot FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.subject_kind,r.lot_id,r.economic_operation_key_sha256)
        =(effect.tenant_id,effect.portfolio_id,effect.portfolio_version,'LOT',p_replay.lot_id,effect.effect_key_sha256);
    IF dayu_platform._append_shadow_projection_receipt_v1_internal(effect.tenant_id,effect.portfolio_id,
        effect.portfolio_version,'LOT',p_replay.lot_id,effect.effect_key_sha256,'ADMISSION',p_replay.pre_e_bytes,
        effect.created_at) IS DISTINCT FROM observed_lot THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR member IN SELECT m.* FROM dayu_platform.shadow_admission_reservation_memberships m
        WHERE (m.tenant_id,m.admission_id)=(effect.tenant_id,admission.admission_id) ORDER BY m.membership_ordinal
    LOOP
        IF (member.membership_ordinal,member.reservation_purpose,member.resource_kind)
            IS DISTINCT FROM (member_count,CASE member_count WHEN 0 THEN 'SELL_QUANTITY' ELSE 'SELL_FEE_CASH_CEILING' END,
                CASE member_count WHEN 0 THEN 'QUANTITY' ELSE 'CASH' END)
           OR (member.admission_effect_key_sha256,member.reservation_manifest_root_sha256)
              IS DISTINCT FROM (effect.effect_key_sha256,admission.reservation_manifest_root_sha256)
           OR member.member_sha256 IS DISTINCT FROM dayu_shadow_execution._buy_admission_member_hash_v1(member)
        THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        IF member.required_amount>0 THEN
            SELECT r.* INTO STRICT observation FROM dayu_platform.shadow_projection_receipts r
            WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version,r.projection_receipt_sha256,
                   r.subject_kind,r.reservation_id,r.economic_operation_key_sha256)
                =(member.tenant_id,member.reservation_projection_receipt_id,member.reservation_projection_receipt_version,
                  member.reservation_projection_receipt_sha256,'RESERVATION',member.reservation_id,effect.effect_key_sha256);
            IF dayu_platform._append_shadow_projection_receipt_v1_internal(effect.tenant_id,effect.portfolio_id,
                effect.portfolio_version,'RESERVATION',member.reservation_id,effect.effect_key_sha256,'ADMISSION',
                p_replay.pre_e_bytes,effect.created_at) IS DISTINCT FROM observation THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
        member_count:=member_count+1;
    END LOOP;
    IF member_count<>2 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    SELECT * INTO STRICT expected_order FROM dayu_shadow_execution._plan_sell_order_v1(effect,admission);
    order_row:=expected_order.accepted_order;
    SELECT o.* INTO STRICT actual_order FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.admission_id,o.order_id,o.order_version,o.order_sha256)
        =(effect.tenant_id,admission.admission_id,order_row.order_id,order_row.order_version,order_row.order_sha256);
    SELECT array_agg(e ORDER BY e.event_ordinal) INTO events FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version,e.execution_effect_bundle_id,e.effect_bundle_sha256)
        =(effect.tenant_id,order_row.order_id,order_row.order_version,effect.execution_effect_bundle_id,effect.effect_bundle_sha256);
    IF (actual_order.row_version=order_row.row_version AND actual_order IS DISTINCT FROM order_row)
       OR actual_order.row_version<order_row.row_version OR events IS DISTINCT FROM expected_order.events THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(t ORDER BY t.economic_transaction_ordinal) INTO transactions FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
    SELECT array_agg(p ORDER BY t.economic_transaction_ordinal,p.posting_ordinal) INTO posts
    FROM unnest(transactions) t JOIN dayu_platform.shadow_ledger_postings p
        USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
    plan:=dayu_platform._ledger_effect_plan_v2(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version);
    IF cardinality(transactions) IS DISTINCT FROM effect.expected_ledger_transaction_count
       OR cardinality(posts) IS DISTINCT FROM effect.expected_ledger_posting_count
       OR plan::jsonb IS DISTINCT FROM (convert_from(effect.child_manifest_bytes,'UTF8')::jsonb->'transaction_plan') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(
        effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,transactions,posts);
    FOREACH tx IN ARRAY transactions LOOP
        PERFORM dayu_platform._ledger_original_relations_v2(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version);
    END LOOP;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._commit_locked_sell_admission_v1(
    p_tenant uuid,p_risk_id uuid,p_risk_sha character,p_parent_key character,
    p_head_ordinal bigint,p_head_root character,p_head_sha character,
    p_cash_account uuid,p_lot_receipt uuid,p_lot_receipt_version bigint,p_lot_receipt_sha character
) RETURNS TABLE(
    effect dayu_platform.execution_effect_bundles,admission dayu_platform.shadow_admission_receipts,
    order_row dayu_platform.shadow_orders,transactions dayu_platform.shadow_ledger_transactions[],replayed boolean
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    risk_row dayu_platform.risk_verdicts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    slot record;
    retained dayu_shadow_execution.sell_admission_replay_v1%ROWTYPE;
    readback record;
    request_sha character(64);
    pre_e_bytes bytea;
    selected record;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    cash_old dayu_platform.shadow_cash_accounts%ROWTYPE;
    lot_old dayu_platform.shadow_position_lots%ROWTYPE;
    cash_new dayu_platform.shadow_cash_accounts%ROWTYPE;
    lot_new dayu_platform.shadow_position_lots%ROWTYPE;
    cash_rows dayu_platform.shadow_cash_accounts[];
    lots_before dayu_platform.shadow_position_lots[];
    lots_marked dayu_platform.shadow_position_lots[];
    lots_actual dayu_platform.shadow_position_lots[];
    cash_mutations uuid[];
    lineage jsonb;
    expected_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    actual_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    lot_observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    final_reservations dayu_platform.shadow_reservations[];
    saved_member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    inserted_member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    final_members dayu_platform.shadow_admission_reservation_memberships[];
    detached dayu_platform.execution_effect_bundles%ROWTYPE;
    projected dayu_fill_control.admission_recipe_roots_v1;
    expanded dayu_fill_control.admission_recipe_expansion_v1;
    rule dayu_fill_control.admission_recipe_rule_v1;
    draft record;
    ledger record;
    final_rows record;
    native_rows record;
    orders record;
    n integer;
    stamp timestamptz;
    changed_cash boolean;
    invalid constant text:='SHADOW_SELL_ADMISSION_COMMIT_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'read committed'
       OR current_setting('session_replication_role')<>'origin' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SHADOW_SELL_ADMISSION_REQUIRES_READ_COMMITTED';
    END IF;
    request_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_ADMISSION_REQUEST_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant,p_risk_id,p_risk_sha,p_parent_key,
            p_head_ordinal,p_head_root,p_head_sha,p_cash_account,p_lot_receipt,p_lot_receipt_version,p_lot_receipt_sha),1));
    SELECT r.* INTO retained FROM dayu_shadow_execution.sell_admission_replay_v1 r
    WHERE (r.tenant_id,r.operation_key_sha256)=(p_tenant,p_parent_key);
    IF NOT FOUND THEN
        SELECT r.* INTO STRICT risk_row FROM dayu_platform.risk_verdicts r
        WHERE (r.tenant_id,r.risk_verdict_id,r.verdict_sha256)=(p_tenant,p_risk_id,p_risk_sha);
        SELECT s.decision_slot_id,s.execution_window_id INTO STRICT slot FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.decision_batch_id,
               s.decision_batch_version,s.decision_batch_sha256,s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,
               s.security_id,s.arm_id,s.arm_code)
            =(risk_row.tenant_id,risk_row.experiment_id,risk_row.experiment_version,risk_row.experiment_config_sha256,
              risk_row.decision_batch_id,risk_row.decision_batch_version,risk_row.decision_batch_sha256,
              risk_row.unit_id,risk_row.unit_version,risk_row.unit_sha256,risk_row.candidate_id,risk_row.security_id,
              risk_row.arm_id,risk_row.arm_code);
        IF p_parent_key IS DISTINCT FROM dayu_shadow_execution._sell_admission_operation_key_v1(risk_row,slot.execution_window_id) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||
            slot.decision_slot_id::text||':'||slot.execution_window_id::text,0));
        SELECT r.* INTO retained FROM dayu_shadow_execution.sell_admission_replay_v1 r
        WHERE (r.tenant_id,r.operation_key_sha256)=(p_tenant,p_parent_key);
    END IF;
    IF retained.operation_key_sha256 IS NOT NULL THEN
        IF retained.request_sha256 IS DISTINCT FROM request_sha THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_REQUEST_CONFLICT';
        END IF;
        SELECT * INTO STRICT readback FROM dayu_shadow_execution._read_sell_admission_commit_v1(retained);
        effect:=readback.effect;
        admission:=readback.admission;
        order_row:=readback.order_row;
        transactions:=readback.transactions;
        replayed:=true;
        RETURN NEXT;
        RETURN;
    END IF;
    SELECT q.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,q.decision_batch_id,
           q.decision_batch_version,q.decision_batch_sha256,q.unit_id,q.unit_version,q.unit_sha256,
           q.candidate_id,q.security_id,q.arm_id,q.arm_code,q.portfolio_id,q.portfolio_version,q.portfolio_sha256,q.execution_window_id)
        =(risk_row.tenant_id,risk_row.experiment_id,risk_row.experiment_version,risk_row.experiment_config_sha256,
          risk_row.decision_batch_id,risk_row.decision_batch_version,risk_row.decision_batch_sha256,
          risk_row.unit_id,risk_row.unit_version,risk_row.unit_sha256,risk_row.candidate_id,risk_row.security_id,
          risk_row.arm_id,risk_row.arm_code,risk_row.portfolio_id,risk_row.portfolio_version,risk_row.portfolio_sha256,
          slot.execution_window_id)
    FOR UPDATE OF q;
    IF (checkpoint.state='PROPOSAL_INCLUDED' AND checkpoint.row_version>=2 AND checkpoint.closed_at IS NULL
        AND checkpoint.eligibility_result IS NULL AND checkpoint.failure_code IS NULL
        AND checkpoint.supersession_version=0 AND checkpoint.proposal_id IS NULL
        AND checkpoint.created_effect_bundle_id IS NULL AND checkpoint.last_effect_bundle_id IS NULL
        AND checkpoint.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT selected FROM dayu_shadow_execution._plan_locked_sell_admission_resources_v1(
        p_tenant,p_risk_id,p_risk_sha,p_parent_key,p_head_ordinal,p_head_root,p_head_sha,
        p_cash_account,p_lot_receipt,p_lot_receipt_version,p_lot_receipt_sha) p;
    IF selected.risk IS DISTINCT FROM risk_row OR selected.execution_window_id IS DISTINCT FROM slot.execution_window_id THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY';
    END IF;
    portfolio:=selected.portfolio_before;
    cash_old:=selected.cash_before;
    lot_old:=selected.lot_before;
    changed_cash:=selected.fee_cash_required_minor>0;
    n:=CASE WHEN changed_cash THEN 2 ELSE 1 END;
    IF EXISTS (SELECT 1 FROM dayu_platform.shadow_cash_accounts c
        WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
          AND c.cash_account_id<>cash_old.cash_account_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(l ORDER BY l.lot_id) INTO lots_before FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        =(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256);
    stamp:=clock_timestamp();
    pre_e_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'investment.staged-sell-admission-pre-economic/v1',request_sha,checkpoint.checkpoint_sha256,
        selected.plan_sha256,convert_from(selected.plan_bytes,'UTF8')::json),1);
    expected_anchor:=dayu_platform._economic_plan_authority_v1_internal(portfolio,p_parent_key,'ADMISSION',pre_e_bytes,stamp);
    detached:=jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,to_jsonb(risk_row)||jsonb_build_object(
        'execution_window_id',slot.execution_window_id,'effect_kind','ADMISSION','effect_ordinal',0,
        'execution_effect_bundle_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('ADMISSION_SELL_EFFECT_V1:'||p_parent_key::text,'UTF8')),
        'effect_bundle_version',1,'effect_key_sha256',p_parent_key,
        'economic_commit_ordinal',expected_anchor.economic_commit_ordinal,'created_at',stamp,
        'expected_order_event_count',2,'expected_fill_count',0,'expected_fee_accrual_count',0,
        'expected_admission_reservation_membership_count',2,'expected_reservation_delta_count',n,
        'expected_ledger_transaction_count',n,'expected_ledger_posting_count',2*n,
        'expected_settlement_obligation_count',0,'expected_checkpoint_count',0,'expected_reversal_manifest_count',0,
        'expected_cash_created_count',0,'expected_cash_updated_count',changed_cash::integer,
        'expected_lot_created_count',0,'expected_lot_updated_count',1,'expected_child_count',4+5*n));
    effect:=detached;
    effect.economic_manifest_root_sha256:=expected_anchor.economic_manifest_root_sha256;
    effect.economic_commit_sha256:=expected_anchor.economic_commit_sha256;
    SELECT * INTO STRICT draft FROM dayu_shadow_execution._plan_sell_admission_reservation_rows_v1(
        effect,risk_row,cash_old,lot_old,selected.fee_cash_required_minor);
    SELECT * INTO STRICT ledger FROM dayu_shadow_execution._plan_sell_admission_ledger_v1(
        effect,draft.admission,draft.members,draft.reservations,cash_old,lot_old);
    detached.child_manifest_bytes:=dayu_shadow_execution._build_sell_admission_child_manifest_v1(effect,cash_old,lot_old,
        draft.members,draft.reservation_deltas,dayu_platform._economic_uuid_v1_internal(
            convert_to('ADMISSION_SELL_ORDER_V1:'||p_parent_key::text,'UTF8')),
        ledger.transactions,ledger.postings,ledger.transaction_plan);
    detached.child_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_EFFECT_CHILD_MANIFEST_V2',detached.child_manifest_bytes);

    SELECT jsonb_object_agg('last_'||v.key,v.value) INTO lineage
    FROM jsonb_each(to_jsonb(detached)||jsonb_build_object('effect_bundle_id',detached.execution_effect_bundle_id)) v
    WHERE v.key IN ('decision_batch_id','decision_batch_version','decision_batch_sha256','unit_id','unit_version','unit_sha256',
       'candidate_id','security_id','execution_window_id','effect_kind','effect_ordinal','effect_bundle_id','effect_bundle_version');
    lineage:=lineage||jsonb_build_object('projection_sha256',NULL,'last_effect_bundle_sha256',NULL);
    lot_new:=jsonb_populate_record(lot_old,lineage||jsonb_build_object(
        'row_version',lot_old.row_version+1,'reserved_quantity',lot_old.reserved_quantity+selected.order_quantity));
    cash_new:=cash_old;
    IF changed_cash THEN
        cash_new:=jsonb_populate_record(cash_old,lineage||jsonb_build_object(
            'row_version',cash_old.row_version+1,'ledger_cursor',cash_old.ledger_cursor+1,
            'reserved_minor',cash_old.reserved_minor+selected.fee_cash_required_minor));
    END IF;
    cash_mutations:=CASE WHEN changed_cash THEN ARRAY[cash_old.cash_account_id] ELSE ARRAY[]::uuid[] END;
    SELECT array_agg(CASE WHEN l.lot_id=lot_old.lot_id THEN lot_new ELSE l END ORDER BY l.lot_id)
        INTO lots_marked FROM unnest(lots_before) l;
    rule:=ROW('ADMISSION_FULL_PROJECTION_RECIPE_V1','Q016_V1','Q017_V1','Q018_V1','Q044_V1',
        'ADMISSION_V1','shadow-sell-admission-v1',
        encode(sha256(convert_to('investment.staged-sell-admission-pre-economic/v1','UTF8')),'hex'));
    projected:=dayu_fill_control._admission_recipe_roots_v1(rule,detached,ARRAY[cash_old],ARRAY[cash_new],
        lots_before,lots_marked,cash_mutations,ARRAY[lot_old.lot_id]);
    effect:=detached;
    effect.economic_manifest_root_sha256:=expected_anchor.economic_manifest_root_sha256;
    effect.economic_commit_sha256:=expected_anchor.economic_commit_sha256;
    effect.cash_projection_before_root_sha256:=projected.cash_before_root;
    effect.cash_projection_after_root_sha256:=projected.cash_after_root;
    effect.lot_projection_before_root_sha256:=projected.lot_before_root;
    effect.lot_projection_after_root_sha256:=projected.lot_after_root;
    effect.effect_bundle_sha256:=projected.effect_sha256;
    expanded:=dayu_fill_control._admission_recipe_expand_v1(rule,effect,ARRAY[cash_old],ARRAY[cash_new],lots_before,lots_marked,
        cash_mutations,ARRAY[lot_old.lot_id]);
    cash_new:=(expanded.cash_after)[1];
    SELECT l.* INTO STRICT lot_new FROM unnest(expanded.lot_after) l WHERE l.lot_id=lot_old.lot_id;

    actual_anchor:=dayu_platform._append_shadow_projection_receipt_v1_internal(p_tenant,portfolio.portfolio_id,
        portfolio.portfolio_version,'ECONOMIC_COMMIT',NULL,p_parent_key,'ADMISSION',pre_e_bytes,stamp);
    IF actual_anchor IS DISTINCT FROM expected_anchor THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_platform.execution_effect_bundles SELECT (effect).*;
    SELECT * INTO STRICT final_rows FROM dayu_shadow_execution._plan_sell_admission_reservation_rows_v1(
        effect,risk_row,cash_old,lot_old,selected.fee_cash_required_minor);
    admission:=final_rows.admission;
    final_members:=final_rows.members;
    final_reservations:=final_rows.reservations;
    INSERT INTO dayu_platform.shadow_admission_receipts SELECT (admission).*;
    INSERT INTO dayu_platform.shadow_reservations SELECT * FROM unnest(final_reservations);
    FOR saved_member IN SELECT m.* FROM unnest(final_members) m
        ORDER BY m.membership_ordinal
    LOOP
        reservation:=NULL;
        observation:=NULL;
        IF saved_member.required_amount>0 THEN
            reservation:=final_reservations[saved_member.membership_ordinal+1];
            observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(p_tenant,portfolio.portfolio_id,
                portfolio.portfolio_version,'RESERVATION',reservation.reservation_id,p_parent_key,'ADMISSION',pre_e_bytes,stamp);
        END IF;
        inserted_member:=dayu_shadow_execution._seal_sell_admission_member_row_v1(effect,admission,saved_member,reservation,observation);
        INSERT INTO dayu_platform.shadow_admission_reservation_memberships SELECT (inserted_member).*;
        final_members[saved_member.membership_ordinal+1]:=inserted_member;
    END LOOP;
    SELECT * INTO STRICT orders FROM dayu_shadow_execution._plan_sell_order_v1(effect,admission);
    order_row:=orders.accepted_order;
    INSERT INTO dayu_platform.shadow_orders SELECT (orders.created_order::dayu_platform.shadow_orders).*;
    INSERT INTO dayu_platform.shadow_order_events SELECT ((orders.events)[1]::dayu_platform.shadow_order_events).*;
    UPDATE dayu_platform.shadow_orders o SET state=order_row.state,row_version=order_row.row_version,projection_sha256=order_row.projection_sha256
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_tenant,order_row.order_id,order_row.order_version)
      AND o IS NOT DISTINCT FROM orders.created_order::dayu_platform.shadow_orders;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY'; END IF;
    INSERT INTO dayu_platform.shadow_order_events SELECT ((orders.events)[2]::dayu_platform.shadow_order_events).*;

    IF changed_cash THEN
        UPDATE dayu_platform.shadow_cash_accounts c SET reserved_minor=cash_new.reserved_minor,
            row_version=cash_new.row_version,ledger_cursor=cash_new.ledger_cursor,projection_sha256=cash_new.projection_sha256,
            last_decision_batch_id=cash_new.last_decision_batch_id,last_decision_batch_version=cash_new.last_decision_batch_version,
            last_decision_batch_sha256=cash_new.last_decision_batch_sha256,last_unit_id=cash_new.last_unit_id,
            last_unit_version=cash_new.last_unit_version,last_unit_sha256=cash_new.last_unit_sha256,
            last_candidate_id=cash_new.last_candidate_id,last_security_id=cash_new.last_security_id,
            last_execution_window_id=cash_new.last_execution_window_id,last_effect_kind=cash_new.last_effect_kind,
            last_effect_ordinal=cash_new.last_effect_ordinal,last_effect_bundle_id=cash_new.last_effect_bundle_id,
            last_effect_bundle_version=cash_new.last_effect_bundle_version,last_effect_bundle_sha256=cash_new.last_effect_bundle_sha256
        WHERE (c.tenant_id,c.cash_account_id)=(p_tenant,cash_old.cash_account_id) AND c IS NOT DISTINCT FROM cash_old;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY'; END IF;
    END IF;
    UPDATE dayu_platform.shadow_position_lots l SET reserved_quantity=lot_new.reserved_quantity,
        row_version=lot_new.row_version,projection_sha256=lot_new.projection_sha256,
        last_decision_batch_id=lot_new.last_decision_batch_id,last_decision_batch_version=lot_new.last_decision_batch_version,
        last_decision_batch_sha256=lot_new.last_decision_batch_sha256,last_unit_id=lot_new.last_unit_id,
        last_unit_version=lot_new.last_unit_version,last_unit_sha256=lot_new.last_unit_sha256,
        last_candidate_id=lot_new.last_candidate_id,last_security_id=lot_new.last_security_id,
        last_execution_window_id=lot_new.last_execution_window_id,last_effect_kind=lot_new.last_effect_kind,
        last_effect_ordinal=lot_new.last_effect_ordinal,last_effect_bundle_id=lot_new.last_effect_bundle_id,
        last_effect_bundle_version=lot_new.last_effect_bundle_version,last_effect_bundle_sha256=lot_new.last_effect_bundle_sha256
    WHERE (l.tenant_id,l.lot_id)=(p_tenant,lot_old.lot_id) AND l IS NOT DISTINCT FROM lot_old;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY'; END IF;
    lot_observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(p_tenant,portfolio.portfolio_id,
        portfolio.portfolio_version,'LOT',lot_new.lot_id,p_parent_key,'ADMISSION',pre_e_bytes,stamp);
    IF (lot_observation.observed_row_version,lot_observation.observed_projection_sha256)
        IS DISTINCT FROM (lot_new.row_version,lot_new.projection_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT native_rows FROM dayu_shadow_execution._plan_sell_admission_ledger_v1(
        effect,admission,final_members,final_reservations,cash_old,lot_old);
    IF native_rows.transaction_plan::jsonb IS DISTINCT FROM ledger.transaction_plan::jsonb
       OR dayu_shadow_execution._build_sell_admission_child_manifest_v1(effect,cash_old,lot_old,final_members,
           final_rows.reservation_deltas,order_row.order_id,native_rows.transactions,native_rows.postings,native_rows.transaction_plan)
          IS DISTINCT FROM effect.child_manifest_bytes THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    transactions:=native_rows.transactions;
    IF dayu_platform._post_ledger_transaction_v1_internal(transactions,native_rows.postings) IS DISTINCT FROM transactions THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(c ORDER BY c.cash_account_id) INTO cash_rows FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version);
    SELECT array_agg(l ORDER BY l.lot_id) INTO lots_actual FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version);
    PERFORM dayu_fill_control._admission_recipe_assert_actual_v1(rule,effect,ARRAY[cash_old],cash_rows,
        lots_before,lots_actual,cash_mutations,ARRAY[lot_old.lot_id],projected);

    UPDATE dayu_platform.shadow_portfolios p SET head_economic_commit_ordinal=actual_anchor.economic_commit_ordinal,
        head_economic_manifest_root_sha256=actual_anchor.economic_manifest_root_sha256,
        head_economic_commit_sha256=actual_anchor.economic_commit_sha256,row_version=p.row_version+1
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
      AND p IS NOT DISTINCT FROM portfolio;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY'; END IF;
    INSERT INTO dayu_shadow_execution.sell_admission_replay_v1 VALUES (
        p_tenant,p_parent_key,request_sha,pre_e_bytes,effect.execution_effect_bundle_id,effect.effect_bundle_version,
        effect.effect_bundle_sha256,admission.admission_id,lot_old.lot_id) RETURNING * INTO STRICT retained;
    SELECT * INTO STRICT readback FROM dayu_shadow_execution._read_sell_admission_commit_v1(retained);
    IF (readback.effect,readback.admission,readback.order_row,readback.transactions)
        IS DISTINCT FROM (effect,admission,order_row,transactions) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    replayed:=false;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN deadlock_detected OR serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_admission_operation_key_v1(
    dayu_platform.risk_verdicts,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_sell_admission_commit_v1(
    dayu_shadow_execution.sell_admission_replay_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._commit_locked_sell_admission_v1(
    uuid,uuid,character,character,bigint,character,character,uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_admission_operation_key_v1(dayu_platform.risk_verdicts,uuid),
    dayu_shadow_execution._read_sell_admission_commit_v1(dayu_shadow_execution.sell_admission_replay_v1),
    dayu_shadow_execution._commit_locked_sell_admission_v1(
        uuid,uuid,character,character,bigint,character,character,uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT ON dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_reservations,
    dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_orders,dayu_platform.shadow_order_events,dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
GRANT UPDATE (reserved_quantity,row_version,projection_sha256,last_decision_batch_id,last_decision_batch_version,
    last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
    last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,
    last_effect_bundle_sha256) ON dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
