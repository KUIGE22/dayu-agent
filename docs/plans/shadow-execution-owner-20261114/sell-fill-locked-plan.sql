-- 原六参入口认证后的首笔全量 SELL 成交准备。只锁行和读取确切来源。
CREATE FUNCTION dayu_shadow_execution._plan_locked_initial_sell_fill_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    request_row dayu_shadow_execution.shadow_execution_requests,
    admission_effect dayu_platform.execution_effect_bundles,
    order_before dayu_platform.shadow_orders,order_events dayu_platform.shadow_order_events[],
    portfolio_before dayu_platform.shadow_portfolios,cash_before dayu_platform.shadow_cash_accounts,
    lot_before dayu_platform.shadow_position_lots,checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    members dayu_platform.shadow_admission_reservation_memberships[],reservations dayu_platform.shadow_reservations[],
    policy dayu_platform.quant_policy_snapshots,operation_key character,pre_e_bytes bytea,
    market_snapshot_sha256 character,simulation_policy_sha256 character,market_date date,occurred_at timestamptz,
    quantity numeric,price_minor numeric,notional_minor numeric,incremental_fee_minor numeric,fee_release_minor numeric
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    admission_source record;
    selected_source record;
    receipt dayu_shadow_execution.sell_admission_job_receipts_v1;
    retained dayu_shadow_execution.sell_admission_replay_v1;
    config dayu_fill_control.producer_config_v1;
    retained_admission record;
    job_result dayu_shadow_execution.shadow_commit_result_v1;
    risk dayu_platform.risk_verdicts;
    quantity_member dayu_platform.shadow_admission_reservation_memberships;
    fee_member dayu_platform.shadow_admission_reservation_memberships;
    member_index integer:=0;
    reservation_row dayu_platform.shadow_reservations;
    member_row dayu_platform.shadow_admission_reservation_memberships;
    admission_preimage jsonb;
    cash_detail jsonb;
    lot_observation dayu_platform.shadow_projection_receipts;
    invalid constant text:='SHADOW_SELL_FILL_PARENT_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT q.* INTO STRICT admission_source FROM dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant,p_request) q;
    risk:=admission_source.risk;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||admission_source.decision_slot_id::text||':'||
        admission_source.execution_window_id::text,0));
    SELECT r.* INTO STRICT receipt FROM dayu_shadow_execution.sell_admission_job_receipts_v1 r
    WHERE (r.tenant_id,r.request_id,r.request_record_sha256,r.producer_rule_version,r.config_version,r.config_hash)
        =(p_tenant,p_request,request_row.request_record_sha256,config.producer_rule_version,config.config_version,config.config_hash);
    SELECT r.* INTO STRICT retained FROM dayu_shadow_execution.sell_admission_replay_v1 r
    WHERE (r.tenant_id,r.operation_key_sha256)=(p_tenant,receipt.operation_key_sha256);
    SELECT e.* INTO STRICT admission_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_key_sha256,
           e.proposal_id,e.proposal_version,e.proposal_sha256,e.risk_verdict_id,e.verdict_sha256,e.execution_window_id,e.effect_kind)
        =(p_tenant,retained.effect_id,retained.effect_version,retained.effect_sha256,retained.operation_key_sha256,
          request_row.proposal_id,request_row.proposal_version,request_row.proposal_sha256,risk.risk_verdict_id,
          risk.verdict_sha256,admission_source.execution_window_id,'ADMISSION');
    SELECT c.* INTO STRICT checkpoint_before FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.decision_batch_id,
           c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,
           c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.execution_window_id)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.decision_batch_id,
          risk.decision_batch_version,risk.decision_batch_sha256,risk.unit_id,risk.unit_version,risk.unit_sha256,risk.candidate_id,
          risk.security_id,risk.arm_id,risk.arm_code,risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,
          admission_source.execution_window_id)
    FOR UPDATE OF c;
    IF (checkpoint_before.state='PROPOSAL_INCLUDED' AND checkpoint_before.row_version=2
        AND checkpoint_before.closed_at IS NULL AND checkpoint_before.last_effect_bundle_id IS NULL
        AND checkpoint_before.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint_before))
        IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT p.* INTO STRICT portfolio_before FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256) AND p.state='OPEN'
    FOR UPDATE OF p;
    IF (portfolio_before.head_economic_commit_ordinal,portfolio_before.head_economic_manifest_root_sha256,
        portfolio_before.head_economic_commit_sha256) IS DISTINCT FROM
       (admission_effect.economic_commit_ordinal,admission_effect.economic_manifest_root_sha256,
        admission_effect.economic_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_HEAD_STALE';
    END IF;
    PERFORM 1 FROM dayu_platform.shadow_projection_receipts h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,h.arm_id,h.arm_code,
           h.portfolio_id,h.portfolio_version,h.portfolio_sha256,h.subject_kind,
           h.authority_commit_ordinal,h.authority_manifest_root_sha256,h.authority_commit_sha256)
        =(p_tenant,portfolio_before.experiment_id,portfolio_before.experiment_version,portfolio_before.experiment_config_sha256,
          portfolio_before.arm_id,portfolio_before.arm_code,portfolio_before.portfolio_id,portfolio_before.portfolio_version,
          portfolio_before.portfolio_sha256,'ECONOMIC_COMMIT',portfolio_before.head_economic_commit_ordinal,
          portfolio_before.head_economic_manifest_root_sha256,portfolio_before.head_economic_commit_sha256)
      AND h.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
          convert_to(dayu_platform._economic_q074_hash_json_v1_internal(h),'UTF8'));
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(m ORDER BY m.membership_ordinal) INTO members
    FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id)=(p_tenant,retained.admission_id);
    IF cardinality(members) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    quantity_member:=members[1];
    fee_member:=members[2];
    SELECT c.* INTO STRICT cash_before FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.cash_account_id,c.currency)
        =(p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256,
          admission_source.cash_account_id,portfolio_before.base_currency)
    FOR UPDATE OF c;
    SELECT l.* INTO STRICT lot_before FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.lot_id,l.security_id,l.lot_creation_sha256,l.currency)
        =(p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256,
          quantity_member.reservation_position_lot_id,risk.security_id,quantity_member.reservation_position_lot_creation_sha256,
          cash_before.currency)
    FOR UPDATE OF l;
    SELECT array_agg(l.row_data ORDER BY l.member_ordinal) INTO reservations
    FROM (
        SELECT r AS row_data,m.membership_ordinal AS member_ordinal
        FROM unnest(members) m JOIN dayu_platform.shadow_reservations r
          ON (r.tenant_id,r.reservation_id)=(m.tenant_id,m.reservation_id)
        ORDER BY r.reservation_id FOR UPDATE OF r
    ) l;
    SELECT o.* INTO STRICT order_before FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.admission_id,o.admission_effect_key_sha256)
        =(p_tenant,retained.admission_id,retained.operation_key_sha256)
    FOR UPDATE OF o;

    SELECT r.* INTO STRICT retained_admission FROM dayu_shadow_execution._read_sell_admission_commit_v1(retained) r;
    SELECT r.* INTO STRICT lot_observation FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,r.subject_kind,r.economic_operation_key_sha256,
           r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256,r.lot_id,r.lot_security_id)
        =(p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256,
          'LOT',retained.operation_key_sha256,admission_effect.economic_commit_ordinal,
          admission_effect.economic_manifest_root_sha256,admission_effect.economic_commit_sha256,retained.lot_id,risk.security_id);
    admission_preimage:=convert_from(retained.pre_e_bytes,'UTF8')::jsonb;
    cash_detail:=convert_from(admission_effect.child_manifest_bytes,'UTF8')::jsonb->'families'->'cash_updated'->0->'detail';
    IF (lot_before.lot_id=retained.lot_id AND
        (lot_before.lot_creation_sha256,lot_before.row_version,lot_before.projection_sha256)
           =(lot_observation.lot_creation_sha256,lot_observation.observed_row_version,lot_observation.observed_projection_sha256)
        AND lot_before.projection_sha256=dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',
            convert_to(dayu_platform._economic_q017_hash_json_v1_internal(lot_before),'UTF8'))
        AND checkpoint_before.checkpoint_sha256=(admission_preimage->>2)::character(64)
        AND cash_before.cash_account_id=(admission_preimage->4->>13)::uuid
        AND cash_before.projection_sha256=CASE WHEN cash_before.last_effect_kind='FILL' THEN
            dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(cash_before)
        ELSE dayu_fill_control._admission_q016_projection_v1(cash_before) END
        AND CASE WHEN fee_member.required_amount=0 THEN
            (cash_before.row_version,cash_before.projection_sha256)
                =((admission_preimage->4->>14)::bigint,(admission_preimage->4->>15)::character(64))
        ELSE
            (cash_before.row_version,cash_before.balance_minor,cash_before.reserved_minor,cash_before.last_effect_bundle_sha256)
                =((cash_detail->>'after_version')::bigint,(cash_detail->>'after_balance_minor')::numeric,
                    (cash_detail->>'after_reserved_minor')::numeric,admission_effect.effect_bundle_sha256)
        END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    job_result:=dayu_shadow_execution._sell_admission_job_result_v1(request_row,retained_admission.effect,
        retained_admission.transactions,true);
    PERFORM dayu_shadow_execution._validate_commit_v1(request_row,job_result);
    IF (job_result.result_sha256=receipt.result_sha256 AND order_before IS NOT DISTINCT FROM retained_admission.order_row
        AND order_before.state='ACCEPTED' AND order_before.side='SELL' AND order_before.filled_quantity=0
        AND order_before.ordered_quantity=quantity_member.required_amount AND order_before.ordered_quantity=-risk.accepted_delta_quantity
        AND lot_before.settled_quantity>=order_before.ordered_quantity AND lot_before.reserved_quantity>=order_before.ordered_quantity
        AND cash_before.balance_minor>=cash_before.reserved_minor AND cash_before.reserved_minor>=fee_member.required_amount
        AND cardinality(reservations)=1+(fee_member.required_amount>0)::integer) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH reservation_row IN ARRAY reservations LOOP
        member_index:=member_index+1;
        member_row:=members[member_index];
        IF (reservation_row.reservation_id=member_row.reservation_id AND reservation_row.state='HELD'
            AND reservation_row.initial_amount=member_row.required_amount AND reservation_row.remaining_amount=member_row.required_amount
            AND reservation_row.filled_amount=0 AND reservation_row.released_amount=0
            AND reservation_row.row_version=member_row.reservation_observed_row_version
            AND reservation_row.projection_sha256=member_row.reservation_observed_projection_sha256
            AND reservation_row.projection_sha256=
                (dayu_shadow_execution._seal_sell_admission_reservation_v1(reservation_row)).projection_sha256
            AND reservation_row.resource_identity_sha256 IS NOT DISTINCT FROM member_row.reservation_resource_identity_sha256)
            IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    IF (fee_member.required_amount=0 OR (fee_member.reservation_cash_account_id,fee_member.reservation_cash_currency)
         =(cash_before.cash_account_id,cash_before.currency)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(e ORDER BY e.event_ordinal) INTO order_events FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version,e.order_sha256)
        =(p_tenant,order_before.order_id,order_before.order_version,order_before.order_sha256);
    IF cardinality(order_events) IS DISTINCT FROM 2
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fills f WHERE (f.tenant_id,f.order_id,f.order_version)
            =(p_tenant,order_before.order_id,order_before.order_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fee_accruals f WHERE (f.tenant_id,f.order_id,f.order_version)
            =(p_tenant,order_before.order_id,order_before.order_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_settlement_obligations o WHERE (o.tenant_id,o.order_id,o.order_version)
            =(p_tenant,order_before.order_id,order_before.order_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT s.* INTO STRICT selected_source FROM dayu_shadow_execution._capture_locked_sell_fill_source_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence) s;
    IF selected_source.decision IS DISTINCT FROM 'CANDIDATE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_SOURCE_NOT_EXECUTABLE';
    END IF;
    policy:=selected_source.policy;
    market_snapshot_sha256:=selected_source.market_event_snapshot_sha256;
    simulation_policy_sha256:=selected_source.simulation_policy_sha256;
    market_date:=selected_source.market_date;
    occurred_at:=selected_source.occurred_at;
    quantity:=order_before.ordered_quantity;
    price_minor:=(selected_source.quote->>'price_minor')::numeric;
    notional_minor:=quantity*price_minor;
    IF (selected_source.execution_window_id=order_before.execution_window_id
        AND selected_source.config_sha256=receipt.config_hash AND simulation_policy_sha256=receipt.config_hash
        AND policy.currency=cash_before.currency AND selected_source.source_evidence_bytes IS NOT NULL
        AND occurred_at>=admission_effect.created_at AND isfinite(occurred_at)
        AND quantity>0 AND order_before.lot_size>0 AND mod(quantity,order_before.lot_size)=0
        AND quantity<=selected_source.config_fill_limit AND selected_source.config_fill_limit<=selected_source.unit_fill_limit
        AND price_minor>0 AND price_minor=trunc(price_minor)
        AND notional_minor>0 AND notional_minor<1e26::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_AMOUNT_INVALID';
    END IF;
    incremental_fee_minor:=dayu_platform.fee_cumulative_v1(policy,'SELL',quantity,notional_minor)
        -dayu_platform.fee_cumulative_v1(policy,'SELL',0,0);
    fee_release_minor:=fee_member.required_amount-incremental_fee_minor;
    IF (incremental_fee_minor>=0 AND fee_release_minor>=0
        AND cash_before.balance_minor+notional_minor-incremental_fee_minor<1e38::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_AMOUNT_INVALID';
    END IF;

    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_FILL_OPERATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            admission_effect.effect_key_sha256,order_before.order_id,order_before.order_version,order_before.order_sha256,'FILL',0),1));
    pre_e_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_SELL_FILL_SOURCE_V1',request_row.request_record_sha256,receipt.result_sha256,operation_key,
        admission_effect.effect_bundle_sha256,order_before.projection_sha256,checkpoint_before.checkpoint_sha256,
        portfolio_before.head_economic_commit_ordinal,portfolio_before.head_economic_manifest_root_sha256,
        portfolio_before.head_economic_commit_sha256,cash_before.projection_sha256,lot_before.projection_sha256,
        quantity_member.member_sha256,fee_member.member_sha256,
        encode(sha256(selected_source.source_evidence_bytes),'hex'),dayu_platform.fee_timestamp_json_v1(occurred_at)::json,
        quantity::text,price_minor::text,notional_minor::text,incremental_fee_minor::text,fee_release_minor::text),1);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_locked_initial_sell_fill_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_locked_initial_sell_fill_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
