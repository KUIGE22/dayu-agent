-- O36 的独立方法审批。沿用原 Q56 写入、重放和 O33 的终封重算入口。
CREATE FUNCTION dayu_platform._unit_mixed_metric_method_v1()
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.unit-realized-metric/v1','method','UNIT_SIGNED_MARK_VS_EXECUTION_PPM_V1',
        'trade_formula','trunc((side_sign * (terminal_mark_minor * fill_quantity - fill_notional_minor) - fee_minor) * 1000000 / fill_notional_minor)',
        'side_sign',json_build_object('BUY',1,'SELL',-1),'no_trade_value_ppm',0,
        'trade_source','FULL_SETTLED_ZERO_FEE_BUY_OR_NATIVE_SELL_T0','no_trade_source','NATIVE_PEER_NO_EFFECT',
        'terminal_mark_source','APPROVED_SAME_CUT_OFFICIAL_CLOSE_BASE_CURRENCY'),1)
$body$;

CREATE FUNCTION dayu_platform._read_mixed_unit_terminal_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.common_outcome_ledger_cuts,
    p_unit dayu_platform.quant_experiment_units
) RETURNS TABLE(checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    observation dayu_platform.unit_arm_checkpoint_observation_receipts)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    SELECT x.* INTO STRICT checkpoint FROM dayu_outcome_held.settled_stage_v2 s
    CROSS JOIN LATERAL unnest(s.checkpoints) x
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.ledger_cut_manifest_root_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.ledger_cut_manifest_root_sha256)
      AND (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
          p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256,
          p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,p_unit.candidate_id,p_unit.security_id,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256);
    -- 一个单元执行窗只接受本截点内的全量单笔成交，或已证明从未成交的零效果。
    IF (SELECT count(*) FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
               e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,
               e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.execution_window_id)
            =(checkpoint.tenant_id,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256,
              checkpoint.decision_batch_id,checkpoint.decision_batch_version,checkpoint.decision_batch_sha256,
              checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,
              checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,
              checkpoint.portfolio_sha256,checkpoint.execution_window_id)
          AND e.economic_commit_ordinal<=p_cut.economic_commit_ordinal
          AND e.effect_kind IN ('FILL','PARTIAL_FILL','REVERSAL'))
       <> (CASE WHEN checkpoint.state='SETTLED' THEN 1 ELSE 0 END) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_OUTCOME_SOURCE_INVALID';
    END IF;
    IF checkpoint.state='NO_EFFECT_CLOSED' THEN
        observation:=dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
            p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
            p_cut.ledger_cut_sha256,checkpoint.checkpoint_id,checkpoint.checkpoint_version);
    ELSIF checkpoint.state='SETTLED' THEN
        PERFORM dayu_platform._outcome_cut_ledger_v1(p_cut);
        -- 原 V2 读取器按 Q74/Q66 后像重算精确的同截点 Q76；false 禁止补写缺失回执。
        PERFORM dayu_platform._persist_held_settled_observation_v2(p_common,p_cut,checkpoint,false);
        SELECT x.* INTO STRICT observation FROM dayu_platform.unit_arm_checkpoint_observation_receipts x
        WHERE (x.tenant_id,x.checkpoint_id,x.checkpoint_version,x.observed_checkpoint_sha256,x.observed_checkpoint_state,
               x.observed_row_version,x.observed_at,x.created_at,x.observation_receipt_version)
            =(checkpoint.tenant_id,checkpoint.checkpoint_id,checkpoint.checkpoint_version,checkpoint.checkpoint_sha256,
              checkpoint.state,checkpoint.row_version,p_cut.cut_observed_at,p_cut.cut_observed_at,1)
          AND x.observed_failure_code IS NULL;
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_OUTCOME_SOURCE_INVALID';
    END IF;
    IF (observation.observed_checkpoint_state,observation.observed_checkpoint_sha256,observation.observed_row_version)
       IS DISTINCT FROM (checkpoint.state,checkpoint.checkpoint_sha256,checkpoint.row_version) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_OUTCOME_SOURCE_INVALID';
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_mixed_trade_source_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts,p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_policy dayu_platform.quant_policy_snapshots,p_mark_minor numeric
) RETURNS TABLE(metric_ppm integer,source_frame jsonb)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    terminal dayu_platform.execution_effect_bundles;
    trade dayu_platform.execution_effect_bundles;
    obligation dayu_platform.shadow_settlement_obligations;
    f dayu_platform.shadow_fills;
    fee dayu_platform.shadow_fee_accruals;
    anchor dayu_platform.shadow_projection_receipts;
    ledger dayu_platform.shadow_ledger_transactions[];
    side text;
    metric numeric;
    invalid constant text:='UNIT_MIXED_TRADE_SOURCE_INVALID';
BEGIN
    -- 终点已由原 Q76 重验。BUY 沿原 Q21 的创建 FILL 取经济前驱；SELL 直接使用终态 FILL。
    SELECT e.* INTO STRICT terminal FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_kind,e.effect_ordinal)
        =(p_checkpoint.tenant_id,p_checkpoint.last_effect_bundle_id,p_checkpoint.last_effect_bundle_version,
          p_checkpoint.last_effect_bundle_sha256,p_checkpoint.last_effect_kind,p_checkpoint.last_effect_ordinal);
    IF terminal.effect_kind='SETTLEMENT' THEN
        side:='BUY';
        SELECT x.* INTO STRICT obligation FROM dayu_platform.shadow_settlement_obligations x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
               x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
               x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
               x.execution_window_id)
            =(terminal.tenant_id,terminal.experiment_id,terminal.experiment_version,terminal.experiment_config_sha256,
              terminal.decision_batch_id,terminal.decision_batch_version,terminal.decision_batch_sha256,
              terminal.unit_id,terminal.unit_version,terminal.unit_sha256,terminal.candidate_id,terminal.security_id,
              terminal.arm_id,terminal.arm_code,terminal.portfolio_id,terminal.portfolio_version,terminal.portfolio_sha256,
              terminal.execution_window_id);
        SELECT e.* INTO STRICT trade FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_kind,e.effect_ordinal)
            =(obligation.tenant_id,obligation.created_effect_bundle_id,obligation.created_effect_bundle_version,
              obligation.created_effect_bundle_sha256,obligation.created_effect_kind,obligation.created_effect_ordinal)
          AND e.economic_commit_ordinal<terminal.economic_commit_ordinal AND e.created_at<=terminal.created_at;
        ledger:=dayu_shadow_execution._verify_buy_fill_ledger_v1(trade);
    ELSIF terminal.effect_kind='FILL' THEN
        side:='SELL';
        trade:=terminal;
        ledger:=dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(trade);
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF (trade.effect_kind,trade.effect_ordinal,trade.effect_bundle_version,trade.expected_fill_count,
        trade.expected_fee_accrual_count,trade.expected_reversal_manifest_count)
        IS DISTINCT FROM ('FILL',0,1::bigint,1,1,0)
       OR trade.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',trade.child_manifest_bytes)
       OR trade.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(trade),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
      AND (a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256,
           a.subject_kind,a.economic_operation_kind,a.economic_operation_key_sha256,a.created_at)
        =(trade.economic_commit_ordinal,trade.economic_manifest_root_sha256,trade.economic_commit_sha256,
          'ECONOMIC_COMMIT','FILL',trade.effect_key_sha256,trade.created_at)
      AND a.authority_commit_ordinal BETWEEN 1 AND p_cut.economic_commit_ordinal;
    SELECT x.* INTO STRICT f FROM dayu_platform.shadow_fills x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256,
           x.fill_side,x.fill_ordinal,x.occurred_at)
        =(trade.tenant_id,trade.execution_effect_bundle_id,trade.effect_bundle_version,trade.effect_bundle_sha256,
          side,0,trade.created_at)
      AND (x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,x.decision_batch_version,
           x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,
           x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.execution_window_id)
        =(p_checkpoint.experiment_id,p_checkpoint.experiment_version,p_checkpoint.experiment_config_sha256,
          p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,p_checkpoint.decision_batch_sha256,
          p_checkpoint.unit_id,p_checkpoint.unit_version,p_checkpoint.unit_sha256,p_checkpoint.candidate_id,p_checkpoint.security_id,
          p_checkpoint.arm_id,p_checkpoint.arm_code,p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,
          p_checkpoint.portfolio_sha256,p_checkpoint.execution_window_id);
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    SELECT x.* INTO STRICT fee FROM dayu_platform.shadow_fee_accruals x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256,
           x.order_id,x.order_version,x.order_sha256,x.fill_id,x.fill_ordinal,x.fill_sha256,x.occurred_at,x.fee_ordinal)
        =(f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256,
          f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,f.occurred_at,0);
    IF (p_mark_minor>0 AND f.quantity>0 AND f.notional_minor=f.quantity*f.price_minor AND f.notional_minor>0
        AND (ledger[1]).transaction_amount_minor=f.notional_minor AND (ledger[2]).transaction_amount_minor=f.quantity
        AND fee.cumulative_notional_minor=f.notional_minor AND fee.incremental_fee_minor>=0
        AND fee.incremental_fee_minor=fee.cumulative_fee_minor
        AND fee.fee_sha256=dayu_platform.fee_leaf_sha256_v1(fee,f,p_policy)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF side='BUY' AND (
        (obligation.order_id,obligation.order_version,obligation.order_sha256,obligation.fill_id,obligation.fill_ordinal,
         obligation.fill_sha256,obligation.quantity,obligation.ledger_transaction_id,obligation.transaction_version,
         obligation.transaction_fingerprint,fee.incremental_fee_minor)
        IS DISTINCT FROM (f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,
            f.fill_sha256,f.quantity,(ledger[3]).ledger_transaction_id,(ledger[3]).transaction_version,
            (ledger[3]).transaction_fingerprint,0::numeric)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF side='SELL' AND fee.incremental_fee_minor>0 AND
       (fee.incremental_fee_minor,fee.incremental_fee_minor)
       IS DISTINCT FROM ((ledger[3]).transaction_amount_minor,(ledger[4]).transaction_amount_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    metric:=div(((CASE side WHEN 'BUY' THEN 1 ELSE -1 END)*(p_mark_minor*f.quantity-f.notional_minor)
        -fee.incremental_fee_minor)*1000000,f.notional_minor);
    IF metric NOT BETWEEN -2147483648 AND 2147483647 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_MIXED_TRADE_METRIC_OUT_OF_RANGE';
    END IF;
    metric_ppm:=metric::integer;
    source_frame:=jsonb_build_array(side,f.fill_id,f.fill_sha256,f.quantity::text,f.notional_minor::text,
        fee.fee_sha256,fee.incremental_fee_minor::text,trade.effect_bundle_sha256,anchor.projection_receipt_sha256,
        terminal.effect_bundle_sha256,obligation.obligation_id,
        (SELECT jsonb_agg(x.transaction_fingerprint ORDER BY x.economic_transaction_ordinal) FROM unnest(ledger) x));
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_platform._unit_mixed_metric_method_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_mixed_unit_terminal_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.quant_experiment_units) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_mixed_trade_source_v1(dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.quant_policy_snapshots,numeric)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._unit_mixed_metric_method_v1(),
    dayu_platform._read_mixed_unit_terminal_v1(dayu_platform.common_outcome_snapshots,
        dayu_platform.common_outcome_ledger_cuts,dayu_platform.quant_experiment_units),
    dayu_platform._unit_mixed_trade_source_v1(dayu_platform.common_outcome_ledger_cuts,
        dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.quant_policy_snapshots,numeric)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $install$
DECLARE
    approval constant regprocedure:='dayu_platform._validate_unit_realized_metric_approval_v1()'::regprocedure;
    expected constant regprocedure:=
        'dayu_platform._unit_realized_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text)'::regprocedure;
    target regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='UNIT_MIXED_OUTCOME_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOREACH target IN ARRAY ARRAY[approval,expected] LOOP
        SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
        IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
           OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex') IS DISTINCT FROM
              (CASE WHEN target=approval THEN '26bd97197da48b20cafbcafd384ebbf9058d3050498181955c5ff4ba6e03589f' ELSE '59195088cc87b80948a24647f3b860ef2e8a2fea1d22dce18df82974e85bafd3' END) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        successor:=predecessor.prosrc;
        IF target=approval THEN
            successor:=replace(successor,$before$       OR NEW.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1()$before$,$after$       OR (NEW.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1()
           AND NEW.method_bytes IS DISTINCT FROM dayu_platform._unit_mixed_metric_method_v1())$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'cb47e96634c3914d25a2f36fdaa4e189d84281c49d0c4e4104cff31b3da459f2' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        ELSE
            successor:=replace(successor,$before$    observation_domain text;$before$,$after$    observation_domain text;
    mixed boolean;
    retained record;
    fallback_marker text;
    cancelled boolean:=false;$after$);
            successor:=replace(successor,$before$    IF ROW(approval.policy_snapshot_id,approval.policy_snapshot_version,approval.policy_snapshot_sha256,approval.evaluation_policy_sha256)$before$,$after$    mixed:=approval.method_bytes IS NOT DISTINCT FROM dayu_platform._unit_mixed_metric_method_v1();
    IF ROW(approval.policy_snapshot_id,approval.policy_snapshot_version,approval.policy_snapshot_sha256,approval.evaluation_policy_sha256)$after$);
            successor:=replace(successor,$before$       OR approval.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1()$before$,$after$       OR (NOT mixed AND approval.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1())$after$);
            successor:=replace(successor,$before$    observation_domain:=CASE WHEN p_arm='Q0' THEN$before$,$after$    IF mixed THEN
        SELECT v.* INTO STRICT retained FROM dayu_platform._read_mixed_unit_terminal_v1(p_common,c,u) v;
        o:=retained.observation;
        cancelled:=(o.observed_checkpoint_state,(retained.checkpoint).consumption_disposition)
            =('NO_EFFECT_CLOSED','AUDIT_ONLY_CANCELLED');
        IF NOT cancelled THEN
            fallback_marker:=dayu_platform._mixed_closed_fallback_marker_v1(retained.checkpoint);
        END IF;
    ELSE
    observation_domain:=CASE WHEN p_arm='Q0' THEN$after$);
            successor:=replace(successor,$before$            c.ledger_cut_sha256,x.checkpoint_id,x.checkpoint_version),1));$before$,$after$            c.ledger_cut_sha256,x.checkpoint_id,x.checkpoint_version),1));
    END IF;$after$);
            successor:=replace(successor,$before$            'algorithm_version',1,'itt_state',CASE WHEN p_arm='Q0' THEN 'ELIGIBLE_TRADE' ELSE 'ELIGIBLE_NO_TRADE' END,$before$,$after$            'algorithm_version',CASE WHEN mixed THEN 2 ELSE 1 END,
            'itt_state',CASE WHEN cancelled THEN 'CANCELLED' WHEN fallback_marker IS NOT NULL THEN 'FALLBACK'
                WHEN o.observed_checkpoint_state='SETTLED' THEN 'ELIGIBLE_TRADE' ELSE 'ELIGIBLE_NO_TRADE' END,$after$);
            successor:=replace(successor,$before$    IF p_arm='Q0' THEN
        SELECT m.* INTO STRICT mark$before$,$after$    IF o.observed_checkpoint_state='SETTLED' THEN
        SELECT m.* INTO STRICT mark$after$);
            successor:=replace(successor,$before$        SELECT v.metric_ppm,v.source_frame INTO STRICT result.realized_metric_ppm,proof
        FROM dayu_platform._unit_realized_buy_source_v1(c,o,policy,mark.price_minor,mark.mark_at) v;$before$,$after$        IF mixed THEN
            SELECT v.metric_ppm,v.source_frame INTO STRICT result.realized_metric_ppm,proof
            FROM dayu_platform._unit_mixed_trade_source_v1(c,retained.checkpoint,policy,mark.price_minor) v;
        ELSE
            SELECT v.metric_ppm,v.source_frame INTO STRICT result.realized_metric_ppm,proof
            FROM dayu_platform._unit_realized_buy_source_v1(c,o,policy,mark.price_minor,mark.mark_at) v;
        END IF;$after$);
            successor:=replace(successor,$before$    ELSE
        SELECT b.* INTO STRICT binding$before$,$after$    ELSIF cancelled THEN
        proof:=jsonb_build_array('NATIVE_CANCELLED_NO_EFFECT',(retained.checkpoint).proposal_line_sha256,
                                 (retained.checkpoint).evidence_sha256,o.observed_checkpoint_sha256);
        result.realized_metric_ppm:=0;
    ELSIF mixed THEN
        proof:=jsonb_build_array('NATIVE_PEER_NO_EFFECT',o.observed_checkpoint_sha256);
        result.realized_metric_ppm:=0;
    ELSE
        SELECT b.* INTO STRICT binding$after$);
            successor:=replace(successor,$before$    result.input_manifest_sha256:=$before$,$after$    IF fallback_marker IS NOT NULL THEN
        proof:=jsonb_build_array('FALLBACK',fallback_marker,proof);
    END IF;
    result.input_manifest_sha256:=$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'4776126e2207cd2c62aaa6e4b1a4bede5e2fa3452538c2dbdd8a4c386d5f5eed' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        END IF;
        definition:=pg_get_functiondef(target);
        IF length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        EXECUTE replace(definition,predecessor.prosrc,successor);
        SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;
END;
$install$;
