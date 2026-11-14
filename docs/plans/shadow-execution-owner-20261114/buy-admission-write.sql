-- 首笔正额 Q0 BUY。原执行入口认证原始 token，以下五键 producer 只供原 owner 调用。
GRANT INSERT ON dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,
    dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.shadow_reservations TO dayu_platform_function_owner;
GRANT UPDATE (reserved_minor,ledger_cursor,row_version,projection_sha256,last_decision_batch_id,last_decision_batch_version,
    last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
    last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,
    last_effect_bundle_sha256) ON dayu_platform.shadow_cash_accounts TO dayu_platform_function_owner;
GRANT UPDATE (head_economic_commit_ordinal,head_economic_manifest_root_sha256,head_economic_commit_sha256,row_version)
ON dayu_platform.shadow_portfolios TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_orders,dayu_platform.shadow_order_events,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,
    dayu_platform.shadow_settlement_obligations
TO dayu_platform_function_owner;

-- 用原 v6 字节语义装配结果。调用方随后运行原结果验证器。
CREATE FUNCTION dayu_shadow_execution._buy_admission_execution_result_v1(
    p_request dayu_shadow_execution.shadow_execution_requests,
    p_effect dayu_platform.execution_effect_bundles,p_tx dayu_platform.shadow_ledger_transactions
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE c dayu_shadow_execution.shadow_commit_result_v1;
BEGIN
    c.tenant_id:=p_request.tenant_id;
    c.request_id:=p_request.request_id;
    c.job_run_id:=p_request.job_run_id;
    c.proposal_id:=p_request.proposal_id;
    c.proposal_version:=p_request.proposal_version;
    c.proposal_sha256:=p_request.proposal_sha256;
    c.effects:=ARRAY[ROW(p_effect.effect_key_sha256,p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,
        p_effect.economic_commit_sha256,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256)
        ::dayu_shadow_execution.economic_effect_ref_v1];
    c.transactions:=ARRAY[ROW(p_tx.ledger_transaction_id,p_tx.transaction_version,p_tx.transaction_fingerprint,
        p_tx.economic_commit_ordinal,p_tx.economic_transaction_ordinal)::dayu_shadow_execution.ledger_transaction_ref_v1];
    c.result_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',c.tenant_id,'request_id',c.request_id,
        'job_run_id',c.job_run_id,'proposal_id',c.proposal_id,'proposal_version',c.proposal_version,'proposal_sha256',c.proposal_sha256,
        'effects',pg_catalog.array_to_json(c.effects),'transactions',pg_catalog.array_to_json(c.transactions)),1);
    c.result_sha256:=pg_catalog.encode(pg_catalog.sha256(c.result_bytes),'hex');
    c.replayed:=false;
    RETURN c;
END;
$body$;

-- 由实际账本及全 G04 子项重新验证。重放不调用 O14 写入口。
CREATE FUNCTION dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(
    p_tenant uuid,p_effect uuid,p_effect_version bigint,p_tx uuid,p_tx_version bigint
) RETURNS json
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    actual_posts dayu_platform.shadow_ledger_postings[];
    actual_plan json;
BEGIN
    SELECT t.* INTO STRICT actual_tx FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.ledger_transaction_id,t.transaction_version)=(p_tenant,p_tx,p_tx_version);
    SELECT pg_catalog.array_agg(p ORDER BY p.posting_ordinal) INTO actual_posts FROM dayu_platform.shadow_ledger_postings p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version)=(p_tenant,p_tx,p_tx_version);
    IF pg_catalog.cardinality(actual_posts) IS DISTINCT FROM 2 OR actual_tx.transaction_kind IS DISTINCT FROM 'RESERVE'
       OR (actual_tx.effect_effect_bundle_id,actual_tx.effect_effect_bundle_version) IS DISTINCT FROM
          (p_effect,p_effect_version) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_LEDGER_INVALID';
    END IF;
    PERFORM dayu_platform._ledger_native_relations_v1_internal(p_tenant,p_tx,p_tx_version,ARRAY[actual_tx],actual_posts);
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(actual_tx,'ADMISSION','RESERVE_CASH',actual_posts);
    PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(
        p_tenant,p_effect,p_effect_version,ARRAY[actual_tx],actual_posts);
    actual_plan:=dayu_platform._ledger_effect_plan_v2(p_tenant,p_effect,p_effect_version);
    PERFORM dayu_platform._ledger_original_relations_v2(p_tenant,p_tx,p_tx_version);
    RETURN actual_plan;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_LEDGER_INVALID';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._produce_proposal_effects_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    slot record;
    lock_key bigint;
    replay dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
    result dayu_shadow_execution.shadow_commit_result_v1;
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    source record;
    plan record;
    carrier record;
    draft record;
    final record;
    reservation_plan record;
    order_result record;
    stamp timestamptz;
    rule dayu_fill_control.admission_recipe_rule_v1;
    preimage bytea;
    effect_shell dayu_platform.execution_effect_bundles%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    expected_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    actual_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    actual_member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    cash_old dayu_platform.shadow_cash_accounts%ROWTYPE;
    cash_new dayu_platform.shadow_cash_accounts%ROWTYPE;
    cash_actual dayu_platform.shadow_cash_accounts%ROWTYPE;
    portfolio_old dayu_platform.shadow_portfolios%ROWTYPE;
    portfolio_new dayu_platform.shadow_portfolios%ROWTYPE;
    portfolio_actual dayu_platform.shadow_portfolios%ROWTYPE;
    lots_actual dayu_platform.shadow_position_lots[];
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    reserved_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    posts dayu_platform.shadow_ledger_postings[];
    actual_plan json;
    order_event dayu_platform.shadow_order_events%ROWTYPE;
    order_count integer:=0;
    event_prior_sha char(64);
    event_doc json;
    invalid constant text:='SHADOW_BUY_ADMISSION_WRITE_INVALID';
BEGIN
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    replay:=dayu_shadow_execution._read_buy_admission_replay_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF replay.request_id IS NOT NULL THEN
        result:=replay.result;
        SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
            = (p_tenant,(result.effects[1]).effect_id,(result.effects[1]).effect_version);
        PERFORM dayu_shadow_execution._assert_actual_buy_admission_effect_v1(effect);
        actual_anchor:=dayu_platform._append_shadow_projection_receipt_v1_internal(
            p_tenant,(replay.anchor).portfolio_id,(replay.anchor).portfolio_version,'ECONOMIC_COMMIT',NULL,
            replay.operation_key,'ADMISSION',replay.pre_e_bytes,replay.occurred_at);
        IF actual_anchor IS DISTINCT FROM replay.anchor THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts a
        WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
            = (p_tenant,(result.effects[1]).effect_id,(result.effects[1]).effect_version,(result.effects[1]).effect_sha256);
        SELECT m.* INTO STRICT member FROM dayu_platform.shadow_admission_reservation_memberships m
        WHERE (m.tenant_id,m.admission_id)=(p_tenant,admission.admission_id);
        IF admission.admission_fingerprint IS DISTINCT FROM dayu_shadow_execution._buy_admission_receipt_hash_v1(admission)
           OR member.member_sha256 IS DISTINCT FROM dayu_shadow_execution._buy_admission_member_hash_v1(member)
           OR member.reservation_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(
            'ADMISSION_RESERVATION_V5:'||dayu_platform._economic_hash_v1_internal(
                'DAYU_ADMISSION_PRE_E_INTENT_V5',replay.pre_e_bytes)::text||':0','UTF8')) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 重放要求先看见真实历史观察，禁止缺失时借原 appender 创建新观察。
        SELECT r.* INTO STRICT observation FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version,r.projection_receipt_sha256)
            = (p_tenant,member.reservation_projection_receipt_id,member.reservation_projection_receipt_version,
               member.reservation_projection_receipt_sha256);
        IF observation.subject_kind IS DISTINCT FROM 'RESERVATION'
           OR observation.reservation_id IS DISTINCT FROM member.reservation_id
           OR observation.economic_operation_key_sha256 IS DISTINCT FROM replay.operation_key
           OR dayu_platform._append_shadow_projection_receipt_v1_internal(
                p_tenant,(replay.anchor).portfolio_id,(replay.anchor).portfolio_version,'RESERVATION',member.reservation_id,
                replay.operation_key,'ADMISSION',replay.pre_e_bytes,replay.occurred_at) IS DISTINCT FROM observation THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- Q45 的原 G04 只校验身份与序号。候选事件历史另外重算字节摘要和顺序链。
        FOR order_event IN SELECT e.* FROM dayu_platform.shadow_order_events e
        WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
            = (p_tenant,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
        ORDER BY e.event_ordinal LOOP
            event_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(order_event.event_bytes);
            IF order_event.event_ordinal IS DISTINCT FROM order_count
               OR (event_doc->>'prior_event_sha256')::char(64) IS DISTINCT FROM event_prior_sha
               OR event_doc->>'schema' IS DISTINCT FROM 'investment.shadow-buy-admission-order-event-candidate/v1'
               OR order_event.event_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
                    'DAYU_BUY_ADMISSION_ORDER_EVENT_CANDIDATE_V1',order_event.event_bytes) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            order_count:=order_count+1;
            event_prior_sha:=order_event.event_sha256;
        END LOOP;
        IF order_count<>2 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(p_tenant,
            (result.effects[1]).effect_id,(result.effects[1]).effect_version,
            (result.transactions[1]).ledger_transaction_id,(result.transactions[1]).transaction_version);
        PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
        RETURN result;
    END IF;

    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    -- 此部署只允许已经固定的首笔 BUY 配方。规则绑定保留于原 009 roots。
    rule:=ROW('ADMISSION_FULL_PROJECTION_RECIPE_V1','Q016_V1','Q017_V1','Q018_V1','Q044_V1',
        'ADMISSION_V1','shadow-buy-admission-v1','3da889ddc6c14bb058cbaec472c66738254ce20b8dab74309f6f4cb749297757')
        ::dayu_fill_control.admission_recipe_rule_v1;
    IF config.producer_rule_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_ADMISSION_RULE_UNSUPPORTED';
    END IF;
    -- 与锁后捕获共用 slot/window 锁键，必须在首次接触 Q48 前取得。
    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    SELECT s.decision_slot_id,s.execution_window_id INTO STRICT slot
    FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
           s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
        = ((source.line).tenant_id,(source.line).experiment_id,(source.line).experiment_version,
           (source.line).experiment_config_sha256,(source.line).decision_batch_id,(source.line).decision_batch_version,
           (source.line).decision_batch_sha256,(source.line).unit_id,(source.line).unit_version,
           (source.line).unit_sha256,(source.line).candidate_id,(source.line).security_id,
           (source.line).arm_id,(source.line).arm_code);
    lock_key:=pg_catalog.hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||slot.decision_slot_id::text||':'||slot.execution_window_id::text,0);
    PERFORM pg_catalog.pg_advisory_xact_lock(lock_key);
    checkpoint:=dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF checkpoint.state='TREATMENT_TERMINAL' THEN
        SELECT * INTO STRICT source FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
        PERFORM dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(checkpoint,source.line,source.risk);
    END IF;
    SELECT * INTO STRICT plan FROM dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    IF (plan.reserve_amount_minor>0 AND plan.reserve_amount_minor<1e26::numeric AND (plan.line).arm_code='Q0'
        AND plan.order_id=dayu_shadow_execution._plan_buy_admission_order_id_v1(plan.intent_root)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    portfolio_old:=plan.portfolio_before;
    stamp:=pg_catalog.clock_timestamp();
    expected_anchor:=dayu_platform._economic_plan_authority_v1_internal(
        portfolio_old,plan.operation_key,'ADMISSION',plan.pre_e_bytes,stamp);
    SELECT * INTO STRICT carrier FROM dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(
        plan.line,plan.risk,plan.checkpoint_before,portfolio_old,plan.cash_before,plan.lots_before,
        plan.operation_key,plan.effect_id,plan.reserve_amount_minor,stamp);
    effect_shell:=carrier.effect_before_roots;
    cash_old:=plan.cash_before;
    SELECT * INTO STRICT draft FROM dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(
        effect_shell,plan.risk,cash_old,plan.intent_root,plan.resource_identity_sha256,plan.reserve_amount_minor);
    effect_shell.economic_manifest_root_sha256:=expected_anchor.economic_manifest_root_sha256;
    effect_shell.economic_commit_sha256:=expected_anchor.economic_commit_sha256;
    SELECT * INTO STRICT source FROM dayu_shadow_execution._plan_buy_admission_ledger_v1(
        effect_shell,plan.line,cash_old,plan.admission_id,plan.reservation_id,plan.resource_identity_sha256,
        plan.ledger_transaction_id,plan.reserve_amount_minor);
    preimage:=dayu_shadow_execution._build_buy_admission_child_manifest_v1(effect_shell,cash_old,draft.member_shell,
        draft.reservation_delta,plan.order_id,source.transaction_row,source.posting_rows,source.transaction_plan);
    SELECT * INTO STRICT final FROM dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(
        rule,carrier.effect_before_roots,portfolio_old,carrier.cash_before,carrier.cash_after_markers,
        carrier.lot_before,plan.pre_e_bytes,preimage,expected_anchor);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    actual_anchor:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,'ECONOMIC_COMMIT',NULL,
        plan.operation_key,'ADMISSION',plan.pre_e_bytes,stamp);
    IF actual_anchor IS DISTINCT FROM expected_anchor THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    effect:=final.effect;
    INSERT INTO dayu_platform.execution_effect_bundles SELECT (effect).*;
    SELECT * INTO STRICT reservation_plan FROM dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(
        effect,plan.risk,cash_old,plan.intent_root,plan.resource_identity_sha256,plan.reserve_amount_minor);
    reservation:=reservation_plan.reservation;
    admission:=reservation_plan.admission;
    IF dayu_platform.encode_pg_retained_json_value_v1(reservation_plan.reservation_delta,1) IS DISTINCT FROM
       dayu_platform.encode_pg_retained_json_value_v1(draft.reservation_delta,1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_platform.shadow_reservations SELECT (reservation).*;
    observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,'RESERVATION',reservation.reservation_id,
        plan.operation_key,'ADMISSION',plan.pre_e_bytes,stamp);
    INSERT INTO dayu_platform.shadow_admission_receipts SELECT (admission).*;
    member:=dayu_shadow_execution._seal_buy_admission_member_row_v1(effect,admission,reservation,observation);
    INSERT INTO dayu_platform.shadow_admission_reservation_memberships SELECT (member).* RETURNING * INTO actual_member;
    IF actual_member IS DISTINCT FROM member THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT order_result FROM dayu_shadow_execution._write_buy_admission_order_v1(
        plan.intent_root,effect,admission,member);
    IF (order_result.order_row).order_id IS DISTINCT FROM plan.order_id
       OR pg_catalog.cardinality(order_result.order_events) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    cash_new:=final.cash_after;
    UPDATE dayu_platform.shadow_cash_accounts c SET
        reserved_minor=cash_new.reserved_minor,ledger_cursor=cash_new.ledger_cursor,row_version=cash_new.row_version,
        projection_sha256=cash_new.projection_sha256,last_decision_batch_id=cash_new.last_decision_batch_id,
        last_decision_batch_version=cash_new.last_decision_batch_version,last_decision_batch_sha256=cash_new.last_decision_batch_sha256,
        last_unit_id=cash_new.last_unit_id,last_unit_version=cash_new.last_unit_version,last_unit_sha256=cash_new.last_unit_sha256,
        last_candidate_id=cash_new.last_candidate_id,last_security_id=cash_new.last_security_id,
        last_execution_window_id=cash_new.last_execution_window_id,last_effect_kind=cash_new.last_effect_kind,
        last_effect_ordinal=cash_new.last_effect_ordinal,last_effect_bundle_id=cash_new.last_effect_bundle_id,
        last_effect_bundle_version=cash_new.last_effect_bundle_version,last_effect_bundle_sha256=cash_new.last_effect_bundle_sha256
    WHERE (c.tenant_id,c.cash_account_id)=(p_tenant,cash_old.cash_account_id) AND c IS NOT DISTINCT FROM cash_old
    RETURNING c.* INTO STRICT cash_actual;
    IF cash_actual IS DISTINCT FROM cash_new THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    tx:=source.transaction_row;
    tx.effect_effect_bundle_sha256:=effect.effect_bundle_sha256;
    posts:=source.posting_rows;
    reserved_post:=posts[1];
    reserved_post.reservation_creation_sha256:=reservation.reservation_creation_sha256;
    posts[1]:=reserved_post;
    IF dayu_platform._post_ledger_transaction_v1_internal(ARRAY[tx],posts) IS DISTINCT FROM ARRAY[tx] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    actual_plan:=dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(
        p_tenant,effect.execution_effect_bundle_id,effect.effect_bundle_version,tx.ledger_transaction_id,tx.transaction_version);
    IF dayu_platform.encode_pg_retained_json_value_v1(actual_plan,1) IS DISTINCT FROM
       dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(source.transaction_plan),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT COALESCE(pg_catalog.array_agg(l ORDER BY l.lot_id),ARRAY[]::dayu_platform.shadow_position_lots[])
    INTO lots_actual FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        = (p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version,portfolio_old.portfolio_sha256);
    PERFORM dayu_fill_control._admission_recipe_assert_actual_v1(rule,effect,carrier.cash_before,ARRAY[cash_actual],
        carrier.lot_before,lots_actual,carrier.mutated_cash,carrier.mutated_lots,final.projection_roots);

    result:=dayu_shadow_execution._buy_admission_execution_result_v1(request_row,effect,tx);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    portfolio_new:=portfolio_old;
    portfolio_new.head_economic_commit_ordinal:=actual_anchor.economic_commit_ordinal;
    portfolio_new.head_economic_manifest_root_sha256:=actual_anchor.economic_manifest_root_sha256;
    portfolio_new.head_economic_commit_sha256:=actual_anchor.economic_commit_sha256;
    portfolio_new.row_version:=portfolio_old.row_version+1;
    UPDATE dayu_platform.shadow_portfolios p SET
        head_economic_commit_ordinal=portfolio_new.head_economic_commit_ordinal,
        head_economic_manifest_root_sha256=portfolio_new.head_economic_manifest_root_sha256,
        head_economic_commit_sha256=portfolio_new.head_economic_commit_sha256,row_version=portfolio_new.row_version
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_tenant,portfolio_old.portfolio_id,portfolio_old.portfolio_version)
      AND p IS NOT DISTINCT FROM portfolio_old
    RETURNING p.* INTO STRICT portfolio_actual;
    IF portfolio_actual IS DISTINCT FROM portfolio_new THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._retain_buy_admission_replay_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,plan.pre_e_bytes,actual_anchor,stamp,result);
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._buy_admission_execution_result_v1(
    dayu_shadow_execution.shadow_execution_requests,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions
) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(uuid,uuid,bigint,uuid,bigint)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._buy_admission_execution_result_v1(
    dayu_shadow_execution.shadow_execution_requests,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions),
    dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(uuid,uuid,bigint,uuid,bigint),
    dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
