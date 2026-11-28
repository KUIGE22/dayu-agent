-- 首笔完整 BUY 的锁后经济来源和金额。调用方先完成原六键租约认证，随后消费同一事务的计划。
CREATE FUNCTION dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(
    p_tenant uuid,p_config_hash char(64),p_policy dayu_platform.quant_policy_snapshots,
    p_security uuid,p_lot_size numeric,p_simulation json
) RETURNS TABLE (unit_policy_artifact json,unit_fill_limit numeric)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    projection json;
    policy_doc json;
    manifest json;
    receipt json;
    roster json[];
    source json;
    stored record;
    unit_row json;
    quote json:=p_simulation->'market'->'quote';
    invalid constant text:='SHADOW_BUY_FILL_UNIT_POLICY_INVALID';
BEGIN
    projection:=dayu_platform.fee_policy_projection_json_v1(p_policy)::json;
    policy_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_policy.policy_bytes);
    unit_policy_artifact:=projection->'unit_policy_manifest';
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,unit_policy_artifact,p_config_hash);
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.media_type,a.content_mode INTO STRICT stored
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,(unit_policy_artifact->>'artifact_id')::uuid,(unit_policy_artifact->>'artifact_version')::bigint,
           (unit_policy_artifact->>'artifact_content_sha256')::char(64),'investment.execution-unit-policy-manifest',1,'SEALED',
           unit_policy_artifact->>'producer_receipt_schema_name',
           (unit_policy_artifact->>'producer_receipt_schema_version')::integer,
           (unit_policy_artifact->>'producer_receipt_sha256')::char(64))
      AND a.media_type='application/json' AND a.content_mode='INLINE';
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(stored.inline_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(pg_catalog.json_build_object(
        'source',unit_policy_artifact,'media_type',stored.media_type,'content_mode',stored.content_mode,
        'producer_receipt_bytes_hex',pg_catalog.encode(stored.producer_receipt_bytes,'hex')));
    roster:=dayu_platform.sources_pg_retained_execution_unit_policy_manifest_v1(manifest,unit_policy_artifact,receipt);
    IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.to_json(roster),1)
           IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(unit_policy_artifact,manifest,'INLINE',NULL,roster)
           IS DISTINCT FROM unit_policy_artifact->>'artifact_content_sha256'
       OR pg_catalog.json_array_length(manifest->'unit_policies') IS DISTINCT FROM (policy_doc->>'unit_policy_count')::integer
       OR (manifest->'knowledge'->'window')::jsonb IS DISTINCT FROM ((p_simulation->'window')::jsonb-'knowledge_cutoff')
       OR (manifest->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM
          (p_simulation->'window'->>'knowledge_cutoff')::timestamptz
       OR (manifest->'knowledge'->'calendar')::jsonb IS DISTINCT FROM (p_simulation->'calendar'->'artifact')::jsonb
       OR (manifest->'currency_unit')::jsonb IS DISTINCT FROM (quote->'currency_unit')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH source IN ARRAY roster LOOP
        PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
            p_tenant,dayu_platform.intrinsic_pg_retained_source_v1(source),p_config_hash);
    END LOOP;
    SELECT u.value INTO STRICT unit_row FROM pg_catalog.json_array_elements(manifest->'unit_policies') u
    WHERE u.value->>'security_id'=p_security::text;
    IF (unit_row->>'lot_size')::numeric IS DISTINCT FROM p_lot_size
       OR (unit_row->'execution_instrument')::jsonb IS DISTINCT FROM (quote->'instrument')::jsonb
       OR (unit_row->'currency_unit')::jsonb IS DISTINCT FROM (quote->'currency_unit')::jsonb
       OR (unit_row->'quantity_unit')::jsonb IS DISTINCT FROM (quote->'quantity_unit')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    unit_fill_limit:=(unit_row->'execution_limits'->>'maximum_fill_quantity_per_event')::numeric;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_locked_initial_buy_fill_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    simulation dayu_platform.quant_artifacts,admission_effect dayu_platform.execution_effect_bundles,
    admission dayu_platform.shadow_admission_receipts,member dayu_platform.shadow_admission_reservation_memberships,
    reservation_before dayu_platform.shadow_reservations,order_before dayu_platform.shadow_orders,
    portfolio_before dayu_platform.shadow_portfolios,cash_before dayu_platform.shadow_cash_accounts,
    risk dayu_platform.risk_verdicts,policy dayu_platform.quant_policy_snapshots,
    fill_ordinal integer,quantity numeric,price_minor numeric,notional_minor numeric,incremental_fee_minor numeric,
    reservation_consumed_minor numeric,reservation_released_minor numeric,reservation_remaining_minor numeric,
    occurred_at timestamptz,checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    lots_before dayu_platform.shadow_position_lots[],order_events_before dayu_platform.shadow_order_events[],
    market_date date,next_open_at timestamptz,settlement_deadline_at timestamptz,unit_fill_limit numeric,
    line dayu_platform.trade_proposal_lines,unit_policy_artifact json,
    market_snapshot_sha256 char(64),simulation_policy_sha256 char(64)
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    history dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
    effect_ref dayu_shadow_execution.economic_effect_ref_v1;
    transaction_ref dayu_shadow_execution.ledger_transaction_ref_v1;
    source record;
    reread record;
    observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    order_created dayu_platform.shadow_orders%ROWTYPE;
    created_event dayu_platform.shadow_order_events%ROWTYPE;
    cash_detail json;
    preimage record;
    intent json;
    quote json;
    config_doc json;
    config_limit numeric;
    opened_us bigint;
    deadline_us bigint;
    invalid constant text:='SHADOW_INITIAL_BUY_FILL_SOURCE_INVALID';
BEGIN
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    history:=dayu_shadow_execution._read_buy_admission_replay_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF history.request_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_INITIAL_BUY_ADMISSION_REQUIRED';
    END IF;
    effect_ref:=((history.result).effects)[1];
    transaction_ref:=((history.result).transactions)[1];
    SELECT e.* INTO STRICT admission_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        = (p_tenant,effect_ref.effect_id,effect_ref.effect_version,effect_ref.effect_sha256);
    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    line:=source.line;
    risk:=source.risk;
    SELECT (c.checkpoint).* INTO STRICT checkpoint_before
    FROM dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(line,risk,admission_effect.execution_window_id) c;

    SELECT p.* INTO STRICT portfolio_before FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        = (p_tenant,admission_effect.portfolio_id,admission_effect.portfolio_version,admission_effect.portfolio_sha256)
    FOR UPDATE;
    SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts a
    WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
        = (p_tenant,admission_effect.execution_effect_bundle_id,admission_effect.effect_bundle_version,admission_effect.effect_bundle_sha256);
    SELECT m.* INTO STRICT member FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id)=(p_tenant,admission.admission_id);
    SELECT c.* INTO STRICT cash_before FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.cash_account_id,c.currency)
        = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256,
           member.reservation_cash_account_id,member.reservation_cash_currency)
    FOR UPDATE;
    SELECT COALESCE(pg_catalog.array_agg(locked.lot ORDER BY (locked.lot).lot_id),ARRAY[]::dayu_platform.shadow_position_lots[])
    INTO lots_before FROM (
        SELECT l AS lot FROM dayu_platform.shadow_position_lots l
        WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
            = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256)
        ORDER BY l.lot_id FOR UPDATE
    ) locked;
    SELECT r.* INTO STRICT reservation_before FROM dayu_platform.shadow_reservations r
    WHERE (r.tenant_id,r.reservation_id)=(p_tenant,member.reservation_id)
    FOR UPDATE;
    SELECT o.* INTO STRICT order_before FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.admission_id,o.admission_effect_key_sha256,o.admission_reservation_manifest_root_sha256)
        = (p_tenant,admission.admission_id,admission.effect_key_sha256,admission.reservation_manifest_root_sha256)
    FOR UPDATE;
    SELECT r.* INTO STRICT observation FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version)
        = (p_tenant,member.reservation_projection_receipt_id,member.reservation_projection_receipt_version);

    SELECT * INTO STRICT reread FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    cash_detail:=dayu_platform.parse_pg_retained_canonical_document_v1(admission_effect.child_manifest_bytes)
        ->'families'->'cash_updated'->0->'detail';
    IF pg_catalog.row_to_json(source)::text IS DISTINCT FROM pg_catalog.row_to_json(reread)::text
       OR ROW(admission_effect.proposal_id,admission_effect.proposal_version,admission_effect.proposal_sha256,
              admission_effect.risk_verdict_id,admission_effect.verdict_sha256)
          IS DISTINCT FROM ROW(line.proposal_id,line.proposal_version,line.proposal_sha256,risk.risk_verdict_id,risk.verdict_sha256)
       OR ROW(portfolio_before.head_economic_commit_ordinal,portfolio_before.head_economic_manifest_root_sha256,
              portfolio_before.head_economic_commit_sha256)
          IS DISTINCT FROM ROW(admission_effect.economic_commit_ordinal,admission_effect.economic_manifest_root_sha256,
                               admission_effect.economic_commit_sha256)
       OR (order_before.state='ACCEPTED' AND order_before.row_version=2 AND order_before.order_version=1
           AND order_before.side='BUY' AND order_before.filled_quantity=0 AND order_before.closed_at IS NULL
           AND order_before.ordered_quantity=admission.ordered_quantity AND order_before.lot_size=admission.lot_size
           AND order_before.order_id=dayu_shadow_execution._plan_buy_admission_order_id_v1(admission.reservation_manifest_root_sha256)
           AND order_before.created_effect_bundle_sha256=admission_effect.effect_bundle_sha256
           AND order_before.last_effect_bundle_sha256=admission_effect.effect_bundle_sha256
           AND order_before.created_at=admission_effect.created_at
           AND cash_before.row_version=(cash_detail->>'after_version')::bigint
           AND cash_before.row_version=1 AND cash_before.ledger_cursor=1
           AND cash_before.balance_minor=(cash_detail->>'after_balance_minor')::numeric
           AND cash_before.reserved_minor=(cash_detail->>'after_reserved_minor')::numeric
           AND cash_before.last_effect_bundle_sha256=admission_effect.effect_bundle_sha256
           AND cash_before.reserved_minor=reservation_before.remaining_amount
           AND cash_before.balance_minor>=cash_before.reserved_minor) IS NOT TRUE
       OR cash_before.projection_sha256 IS DISTINCT FROM dayu_fill_control._admission_q016_projection_v1(cash_before)
       OR member IS DISTINCT FROM dayu_shadow_execution._seal_buy_admission_member_row_v1(
            admission_effect,admission,reservation_before,observation) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    PERFORM dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(p_tenant,
        effect_ref.effect_id,effect_ref.effect_version,transaction_ref.ledger_transaction_id,transaction_ref.transaction_version);
    SELECT pg_catalog.array_agg(e ORDER BY e.event_ordinal) INTO order_events_before
    FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version)=(p_tenant,order_before.order_id,order_before.order_version);
    IF pg_catalog.cardinality(order_events_before) IS DISTINCT FROM 2
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fills f
          WHERE (f.tenant_id,f.order_id,f.order_version)=(p_tenant,order_before.order_id,order_before.order_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fee_accruals f
          WHERE (f.tenant_id,f.order_id,f.order_version)=(p_tenant,order_before.order_id,order_before.order_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_settlement_obligations o
          WHERE (o.tenant_id,o.order_id,o.order_version)=(p_tenant,order_before.order_id,order_before.order_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_before);
    IF order_before.order_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_CREATION_V6',preimage.creation_preimage)
       OR order_before.projection_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    order_created:=order_before;
    order_created.state:='CREATED';
    order_created.row_version:=1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_created);
    order_created.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage);
    created_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(order_created,NULL,NULL);
    IF order_events_before[1] IS DISTINCT FROM created_event
       OR order_events_before[2] IS DISTINCT FROM dayu_shadow_execution._build_buy_admission_order_event_v1(
            order_before,order_created,created_event) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform.fee_order_exact_v1(order_before);

    -- 锁后由受保护的 SEALED 工件重新证明选中的行情、可交易性与不可变配置。
    simulation:=dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(p_tenant,p_request);
    intent:=dayu_platform.parse_pg_retained_canonical_document_v1(simulation.inline_bytes);
    quote:=intent->'market'->'quote';
    IF (intent->>'decision'='CANDIDATE' AND (intent->'tradability'->>'tradable')::boolean
        AND (intent->'window'->>'execution_window_id')::uuid=order_before.execution_window_id
        AND (quote->>'security_id')::uuid=order_before.security_id
        AND quote->'currency_unit'->>'currency'=cash_before.currency::text
        AND (intent->'tradability'->>'security_id')::uuid=order_before.security_id
        AND (intent->'tradability'->>'execution_window_id')::uuid=order_before.execution_window_id) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    market_snapshot_sha256:=(intent->>'market_event_snapshot_sha256')::char(64);
    simulation_policy_sha256:=(intent->'config'->>'config_hash')::char(64);
    config_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_platform.decode_pg_retained_canonical_base64_v1(intent->'config'->>'inline_bytes'));
    config_limit:=(config_doc->'selection'->>'max_fill_quantity_per_event')::numeric;

    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_platform.baseline_allocation_batches b
      ON (b.tenant_id,b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
        = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
           u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,u.market_event_snapshot_sha256)
        = (p_tenant,line.experiment_id,line.experiment_version,line.experiment_config_sha256,
           line.decision_batch_id,line.decision_batch_version,line.decision_batch_sha256,
           line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id,market_snapshot_sha256)
      AND (b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,b.decision_batch_version,
           b.decision_batch_sha256,b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
           b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
        = (line.experiment_id,line.experiment_version,line.experiment_config_sha256,line.decision_batch_id,line.decision_batch_version,
           line.decision_batch_sha256,line.arm_id,line.arm_code,line.portfolio_id,line.portfolio_version,line.portfolio_sha256,
           line.baseline_allocation_batch_id,line.baseline_version,line.baseline_sha256)
      AND b.state='SEALED' AND p.state='SEALED' AND p.currency=cash_before.currency;
    SELECT s.unit_policy_artifact,s.unit_fill_limit INTO STRICT unit_policy_artifact,unit_fill_limit
    FROM dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(
        p_tenant,simulation_policy_sha256,policy,order_before.security_id,order_before.lot_size,intent) s;

    fill_ordinal:=0;
    quantity:=order_before.ordered_quantity;
    price_minor:=(quote->>'price_minor')::numeric;
    notional_minor:=quantity*price_minor;
    IF (quantity>0 AND order_before.lot_size>0 AND pg_catalog.mod(quantity,order_before.lot_size)=0
        AND config_limit<=unit_fill_limit AND quantity<=config_limit AND quantity<=unit_fill_limit
        AND price_minor>0 AND price_minor=pg_catalog.trunc(price_minor)
        AND notional_minor>0 AND notional_minor<1e26::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_INITIAL_BUY_FILL_AMOUNT_INVALID';
    END IF;
    incremental_fee_minor:=dayu_platform.fee_cumulative_v1(policy,'BUY',quantity,notional_minor)
        -dayu_platform.fee_cumulative_v1(policy,'BUY',0,0);
    reservation_consumed_minor:=notional_minor+incremental_fee_minor;
    reservation_released_minor:=reservation_before.remaining_amount-reservation_consumed_minor;
    reservation_remaining_minor:=0;
    IF (incremental_fee_minor>=0 AND incremental_fee_minor<1e26::numeric AND reservation_released_minor>=0
        AND reservation_released_minor<1e26::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_INITIAL_BUY_FILL_AMOUNT_INVALID';
    END IF;

    market_date:=(intent->'calendar'->>'market_date')::date;
    opened_us:=(intent->'calendar'->>'next_open_pg_us')::bigint;
    deadline_us:=(intent->'calendar'->>'settlement_deadline_pg_us')::bigint;
    next_open_at:=timestamptz '2000-01-01 00:00:00+00'
        +((opened_us/86400000000)::text||' days')::interval
        +((opened_us%86400000000)::text||' microseconds')::interval;
    settlement_deadline_at:=timestamptz '2000-01-01 00:00:00+00'
        +((deadline_us/86400000000)::text||' days')::interval
        +((deadline_us%86400000000)::text||' microseconds')::interval;
    occurred_at:=pg_catalog.clock_timestamp();
    IF (pg_catalog.isfinite(market_date) AND pg_catalog.isfinite(next_open_at) AND pg_catalog.isfinite(settlement_deadline_at)
        AND occurred_at>=admission_effect.created_at AND occurred_at>=(quote->>'published_at')::timestamptz
        AND occurred_at<next_open_at AND next_open_at<settlement_deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_INITIAL_BUY_FILL_TIME_INVALID';
    END IF;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(
    uuid,char(64),dayu_platform.quant_policy_snapshots,uuid,numeric,json) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_locked_initial_buy_fill_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(
    uuid,char(64),dayu_platform.quant_policy_snapshots,uuid,numeric,json),
    dayu_shadow_execution._plan_locked_initial_buy_fill_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
