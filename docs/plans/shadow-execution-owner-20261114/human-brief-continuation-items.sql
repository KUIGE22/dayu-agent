-- O42 首个已验证分支。证实真正空的开放义务与失败检查点集合，缺源即关闭。
-- Q72 有开放义务时必须验证独立的历史 Q76 及原 Q09 恢复策略后才能投影。
-- 只使用留存回执和原生父链。调用者可能已持有 Q79/Q82，此处不锁 Q48。
CREATE FUNCTION dayu_platform._verify_brief_terminal_observation_v1(
    cut dayu_platform.common_outcome_ledger_cuts,
    receipt dayu_platform.unit_arm_checkpoint_observation_receipts
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    expected_kind text;
    receipt_domain text;
    invalid constant text:='OUTCOME_BRIEF_CONTINUATION_SOURCE_INVALID';
BEGIN
    CASE
    WHEN receipt.observed_checkpoint_state='SETTLED' THEN
        expected_kind:='SETTLEMENT';
        receipt_domain:='DAYU_SETTLED_CHECKPOINT_CUT_ID_V1';
    WHEN receipt.arm_code IN ('A1','A2') AND receipt.observed_checkpoint_state='NO_EFFECT_CLOSED' THEN
        expected_kind:='ADMISSION';
        receipt_domain:='DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1';
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END CASE;
    IF (receipt.tenant_id,receipt.experiment_id,receipt.experiment_version,receipt.experiment_config_sha256,
        receipt.arm_id,receipt.arm_code,receipt.portfolio_id,receipt.portfolio_version,receipt.portfolio_sha256)
       IS DISTINCT FROM (cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
        cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
       OR (receipt.observed_at,receipt.created_at,receipt.observation_receipt_version)
          IS DISTINCT FROM (cut.cut_observed_at,cut.cut_observed_at,1::bigint)
       OR receipt.observed_failure_code IS NOT NULL
       OR receipt.observation_receipt_sha256 IS DISTINCT FROM dayu_shadow_execution._settled_observation_hash_v1(receipt)
       OR receipt.observation_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(receipt_domain,cut.tenant_id,
                cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.ledger_cut_sha256,
                receipt.checkpoint_id,receipt.checkpoint_version),1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,
           c.candidate_id,c.security_id,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,
           c.execution_window_id,c.checkpoint_id,c.checkpoint_version)
        =(receipt.tenant_id,receipt.experiment_id,receipt.experiment_version,receipt.experiment_config_sha256,
          receipt.decision_batch_id,receipt.decision_batch_version,receipt.decision_batch_sha256,receipt.unit_id,receipt.unit_version,
          receipt.unit_sha256,receipt.candidate_id,receipt.security_id,receipt.arm_id,receipt.arm_code,receipt.portfolio_id,
          receipt.portfolio_version,receipt.portfolio_sha256,receipt.execution_window_id,receipt.checkpoint_id,receipt.checkpoint_version);
    IF cp.row_version<receipt.observed_row_version
       OR (cp.row_version=receipt.observed_row_version AND ROW(cp.state,cp.failure_code,cp.checkpoint_sha256)
           IS DISTINCT FROM ROW(receipt.observed_checkpoint_state,receipt.observed_failure_code,receipt.observed_checkpoint_sha256))
       OR (expected_kind='ADMISSION' AND receipt.observed_row_version<>3) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.decision_batch_id,e.decision_batch_version,
           e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id)
        =(receipt.tenant_id,receipt.experiment_id,receipt.experiment_version,receipt.experiment_config_sha256,receipt.arm_id,
          receipt.arm_code,receipt.portfolio_id,receipt.portfolio_version,receipt.portfolio_sha256,receipt.decision_batch_id,
          receipt.decision_batch_version,receipt.decision_batch_sha256,receipt.unit_id,receipt.unit_version,receipt.unit_sha256,
          receipt.candidate_id,receipt.security_id,receipt.execution_window_id)
      AND (e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
        =(cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
      AND e.effect_kind=expected_kind;
    IF (isfinite(effect.created_at) AND effect.created_at<=cut.cut_observed_at
        AND effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND EXISTS (
            SELECT 1 FROM dayu_platform.shadow_projection_receipts a
            WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
                   a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.authority_commit_ordinal,
                   a.authority_manifest_root_sha256,a.authority_commit_sha256)
                =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
                  cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,cut.economic_commit_ordinal,
                  cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
              AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind=expected_kind
              AND a.economic_operation_key_sha256=effect.effect_key_sha256
              AND (expected_kind='SETTLEMENT' OR a.created_at=effect.created_at)
              AND dayu_platform._outcome_cut_q74_valid_v1(a)
        )) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF expected_kind='SETTLEMENT' THEN RETURN; END IF;
    IF (effect.effect_ordinal,effect.effect_bundle_version) IS DISTINCT FROM (0,1::bigint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts AS a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
           a.decision_batch_id,a.decision_batch_version,a.decision_batch_sha256,
           a.unit_id,a.unit_version,a.unit_sha256,a.candidate_id,a.security_id,a.execution_window_id,
           a.effect_kind,a.effect_ordinal,a.execution_effect_bundle_id,a.effect_bundle_version,
           a.effect_bundle_sha256,a.effect_key_sha256,a.proposal_id,a.proposal_version,a.proposal_sha256,
           a.risk_verdict_id,a.verdict_sha256)
        = (effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
           effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
           effect.decision_batch_id,effect.decision_batch_version,effect.decision_batch_sha256,
           effect.unit_id,effect.unit_version,effect.unit_sha256,effect.candidate_id,effect.security_id,effect.execution_window_id,
           effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,effect.effect_bundle_version,
           effect.effect_bundle_sha256,effect.effect_key_sha256,effect.proposal_id,effect.proposal_version,effect.proposal_sha256,
           effect.risk_verdict_id,effect.verdict_sha256);
    IF (effect.created_at <= cut.cut_observed_at AND admission.created_at=effect.created_at
        AND effect.expected_child_count=1 AND effect.expected_checkpoint_count=1
        AND ROW(effect.expected_order_event_count,effect.expected_fill_count,effect.expected_fee_accrual_count,
                effect.expected_admission_reservation_membership_count,effect.expected_reservation_delta_count,
                effect.expected_ledger_transaction_count,effect.expected_ledger_posting_count,
                effect.expected_settlement_obligation_count,effect.expected_reversal_manifest_count,
                effect.expected_cash_created_count,effect.expected_cash_updated_count,
                effect.expected_lot_created_count,effect.expected_lot_updated_count)
          = ROW(0,0,0,0,0,0,0,0,0,0,0,0,0)
        AND effect.cash_projection_before_root_sha256=effect.cash_projection_after_root_sha256
        AND effect.lot_projection_before_root_sha256=effect.lot_projection_after_root_sha256
        AND admission.current_quantity=admission.accepted_target_quantity
        AND admission.accepted_delta_quantity=0 AND admission.ordered_quantity=0 AND admission.side IS NULL
        AND admission.expected_reservation_member_count=0
        AND admission.admission_fingerprint=dayu_shadow_execution._buy_admission_receipt_hash_v1(admission)
        AND effect.child_manifest_bytes=dayu_shadow_execution._peer_no_effect_child_manifest_v1(effect,cp,2)
       ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._verify_brief_terminal_observation_v1(
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._verify_brief_terminal_observation_v1(
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._read_brief_continuation_items_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
    p_observed_at timestamptz
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    experiment dayu_platform.quant_experiments%ROWTYPE;
    cuts dayu_platform.common_outcome_ledger_cuts[];
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    roots jsonb:='[]'::jsonb;
    i integer;
    member dayu_platform.unit_outcomes%ROWTYPE;
    arm_cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    receipt dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    latest record;
    pending_items dayu_platform.human_decision_brief_input_items[]:=ARRAY[]::dayu_platform.human_decision_brief_input_items[];
    pending_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    pending_count bigint:=0;
    matched_pending bigint:=0;
    settled_events dayu_platform.shadow_settlement_obligation_events[]:=ARRAY[]::dayu_platform.shadow_settlement_obligation_events[];
    matched bigint:=0;
    member_count bigint;
    cohort_root char(64);
    invalid constant text:='OUTCOME_BRIEF_CONTINUATION_SOURCE_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    -- 与最终 O33 使用相同 Q09→Q10→Q53 顺序。当前调用可能已持有这些锁。
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND p.state='SEALED' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
      AND e.state IN ('FROZEN','EVALUATED') FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED') FOR UPDATE;
    IF common IS DISTINCT FROM p_common
       OR (isfinite(p_observed_at) AND p_observed_at=common.as_of_at AND
           common.cut_sealed_at>=p_observed_at AND common.sealed_at>=common.cut_sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF common.expected_arm_cut_count IS DISTINCT FROM 3
       OR ROW(common.materialized_unit_count,common.materialized_unit_manifest_root_sha256,
              common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,common.horizon_id)
          IS DISTINCT FROM ROW(experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256,
              experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256,experiment.horizon_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(c ORDER BY array_position(arms,c.arm_code::text)) INTO cuts
    FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
          common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,
          common.horizon_id,common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,common.cost_set_sha256,
          common.evaluation_version);
    IF cardinality(cuts) IS DISTINCT FROM 3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    -- 逐臂复核原经济前缀；截点后的 Q10 生命周期和 Q15 头不参与重放。
    FOR i IN 1..3 LOOP
        arm_cut:=cuts[i];
        IF arm_cut.arm_code IS DISTINCT FROM arms[i]
           OR arm_cut.cut_observed_at IS DISTINCT FROM common.cut_sealed_at
           OR arm_cut.created_at IS DISTINCT FROM common.cut_sealed_at
           OR arm_cut.cut_transaction_snapshot_xid IS DISTINCT FROM (cuts[1]).cut_transaction_snapshot_xid
           OR arm_cut.ledger_cut_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(arm_cut)-'ledger_cut_sha256')
           OR arm_cut IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(arm_cut) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        roots:=roots||jsonb_build_array(jsonb_build_array(arm_cut.arm_code,arm_cut.ledger_cut_sha256));
    END LOOP;
    IF common.ledger_cut_manifest_root_sha256 IS DISTINCT FROM
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1',roots) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR latest IN SELECT r.* FROM dayu_platform._read_brief_settlement_cut_v1(common,p_cut) r LOOP
        event:=latest.obligation_event;
        IF latest.is_open THEN
            pending_count:=pending_count+1;
            CONTINUE;
        END IF;
        IF (event.event_kind,event.new_economic_state) IS DISTINCT FROM ('SETTLED','SETTLED')
           OR isfinite(event.business_effective_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        settled_events:=array_append(settled_events,event);
    END LOOP;
    IF pending_count>0 THEN
        -- An OPEN item cannot bypass the full native Q56 source census.
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.unit_outcomes u
            WHERE (u.tenant_id,u.outcome_snapshot_id,u.outcome_snapshot_version)
                =(common.tenant_id,common.outcome_snapshot_id,common.outcome_snapshot_version)
              AND u.eligible_observed_checkpoint_state='SETTLEMENT_DELEGATED'
        ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_OPEN_CONTINUATION_SOURCE_UNAVAILABLE';
        END IF;
        SELECT coalesce(array_agg(projection),pending_items) INTO pending_items
        FROM dayu_platform._read_brief_pending_items_v1(common,p_cut) projection;
        IF cardinality(pending_items) IS DISTINCT FROM pending_count THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    SELECT count(*),dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_UNIT_OUTCOMES_V1',
        coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(x)) ORDER BY
            x.decision_batch_id,x.unit_id,x.unit_version,array_position(ARRAY['Q0','A1','A2'],x.arm_code::text)),'[]'::jsonb))
    INTO member_count,cohort_root
    FROM dayu_platform.unit_outcomes x
    WHERE (x.tenant_id,x.outcome_snapshot_id,x.outcome_snapshot_version)
        =(common.tenant_id,common.outcome_snapshot_id,common.outcome_snapshot_version);
    IF member_count IS DISTINCT FROM common.expected_unit_outcome_count::bigint
       OR cohort_root IS DISTINCT FROM common.unit_outcome_manifest_root_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 逐一核对已封存的三臂 Q56 指向本臂 Q85 和原生 Q48 或 Q76；
    -- 反向核对实体 Q48 避免“无失败”由遗漏检查点伪造。
    IF EXISTS (
        SELECT 1 FROM dayu_platform.unit_arm_continuation_checkpoints c
        JOIN dayu_platform.common_outcome_ledger_cuts a USING
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
             portfolio_id,portfolio_version,portfolio_sha256)
        WHERE (a.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version)
            =(common.tenant_id,common.outcome_snapshot_id,common.outcome_snapshot_version)
          AND NOT EXISTS (
            SELECT 1 FROM dayu_platform.unit_outcomes x
            WHERE (x.tenant_id,x.outcome_snapshot_id,x.outcome_snapshot_version,x.decision_batch_id,x.decision_batch_version,
                   x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code)
                =(a.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version,c.decision_batch_id,c.decision_batch_version,
                  c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.arm_id,c.arm_code)
              AND ROW(coalesce(x.eligible_checkpoint_id,x.ineligible_checkpoint_id),
                      coalesce(x.eligible_checkpoint_version,x.ineligible_checkpoint_version))
                  =ROW(c.checkpoint_id,c.checkpoint_version))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR member IN
        SELECT x.* FROM dayu_platform.unit_outcomes x
        WHERE (x.tenant_id,x.outcome_snapshot_id,x.outcome_snapshot_version)
            =(common.tenant_id,common.outcome_snapshot_id,common.outcome_snapshot_version)
        ORDER BY x.decision_batch_id,x.unit_id,x.unit_version,array_position(ARRAY['Q0','A1','A2'],x.arm_code::text)
    LOOP
        SELECT a.* INTO STRICT arm_cut FROM dayu_platform.common_outcome_ledger_cuts a
        WHERE (a.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version,a.arm_id,a.arm_code)
            =(common.tenant_id,common.outcome_snapshot_id,common.outcome_snapshot_version,member.arm_id,member.arm_code);
        IF member.itt_state='INELIGIBLE_WITH_REASON' THEN
            SELECT c.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
            WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version,c.checkpoint_sha256)
                =(member.tenant_id,member.ineligible_checkpoint_id,member.ineligible_checkpoint_version,member.ineligible_checkpoint_sha256)
              AND c.state='INELIGIBLE_NO_EFFECT_CLOSED' AND c.failure_code IS NULL
              AND c.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(c);
            CONTINUE;
        END IF;
        IF member.eligible_observed_checkpoint_state='FAILED_CLOSED' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_CONTINUATION_INCIDENT_SOURCE_UNAVAILABLE';
        END IF;
        SELECT r.* INTO STRICT receipt FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
        WHERE (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
            =(member.tenant_id,member.eligible_observation_receipt_id,member.eligible_observation_receipt_version,
              member.eligible_observation_receipt_sha256)
          AND (r.observed_checkpoint_state,r.observed_checkpoint_sha256,r.observed_failure_code)
            IS NOT DISTINCT FROM (member.eligible_observed_checkpoint_state,member.eligible_observed_checkpoint_sha256,
                                  member.eligible_observed_failure_code);
        IF receipt.observed_checkpoint_state='SETTLEMENT_DELEGATED' THEN
            SELECT i.* INTO pending_item FROM unnest(pending_items) i
            WHERE ROW(i.oc_checkpoint_observation_receipt_id,i.oc_checkpoint_observation_receipt_version,
                      i.oc_checkpoint_observation_receipt_sha256)
                =ROW(receipt.observation_receipt_id,receipt.observation_receipt_version,receipt.observation_receipt_sha256)
              AND (i.oc_arm_id,i.oc_arm_code,i.oc_unit_id,i.oc_unit_version,i.oc_unit_sha256)
                =(member.arm_id,member.arm_code,member.unit_id,member.unit_version,member.unit_sha256);
            IF NOT FOUND THEN
                IF (member.itt_state,member.missing_reason) IS DISTINCT FROM ('OUTCOME_MISSING','SETTLEMENT_PENDING_AT_CUT') THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                -- Q56 remains the historical observation. Later Q75 settlement
                -- before Q68 can close that obligation without rewriting Q85.
                SELECT x.* INTO STRICT event FROM unnest(settled_events) x
                WHERE (x.tenant_id,x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
                       x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
                       x.portfolio_sha256,x.execution_window_id)
                    =(receipt.tenant_id,receipt.decision_batch_id,receipt.decision_batch_version,receipt.decision_batch_sha256,
                       receipt.unit_id,receipt.unit_version,receipt.unit_sha256,receipt.candidate_id,receipt.security_id,
                       receipt.arm_id,receipt.arm_code,receipt.portfolio_id,receipt.portfolio_version,receipt.portfolio_sha256,
                       receipt.execution_window_id);
                IF NOT EXISTS (
                    SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
                    JOIN dayu_platform.shadow_ledger_postings p USING
                        (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
                    JOIN dayu_platform.execution_effect_bundles e
                      ON (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
                       =(t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
                    JOIN dayu_platform.shadow_projection_receipts a
                      ON (a.tenant_id,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
                          a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
                       =(t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
                         t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
                    WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
                        =(arm_cut.tenant_id,arm_cut.portfolio_id,arm_cut.portfolio_version,arm_cut.portfolio_sha256)
                      AND t.economic_commit_ordinal>arm_cut.economic_commit_ordinal
                      AND t.transaction_kind='T1_RELEASE' AND t.effect_effect_kind='SETTLEMENT' AND t.created_at=event.created_at
                      AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='SETTLEMENT'
                      AND a.economic_operation_key_sha256=e.effect_key_sha256
                      AND dayu_platform._outcome_cut_q74_valid_v1(a)
                      AND p.posting_ordinal=1 AND p.account_kind='SETTLEMENT_OBLIGATION'
                      AND (p.settlement_obligation_id,p.obligation_fill_id,p.obligation_fill_ordinal,p.obligation_fill_sha256,
                           p.obligation_lot_id,p.obligation_lot_creation_sha256)
                        =(event.obligation_id,event.fill_id,event.fill_ordinal,event.fill_sha256,event.lot_id,event.lot_creation_sha256)
                ) THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                matched:=matched+1;
                CONTINUE;
            END IF;
            IF (member.itt_state,member.missing_reason) IS DISTINCT FROM ('OUTCOME_MISSING','SETTLEMENT_PENDING_AT_CUT') THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            matched_pending:=matched_pending+1;
            RETURN NEXT pending_item;
            CONTINUE;
        END IF;
        PERFORM dayu_platform._verify_brief_terminal_observation_v1(arm_cut,receipt);
        IF receipt.observed_checkpoint_state='SETTLED' THEN
            SELECT x.* INTO STRICT event FROM unnest(settled_events) x
            WHERE (x.tenant_id,x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
                   x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
                   x.portfolio_sha256,x.execution_window_id)
                =(receipt.tenant_id,receipt.decision_batch_id,receipt.decision_batch_version,receipt.decision_batch_sha256,
                  receipt.unit_id,receipt.unit_version,receipt.unit_sha256,receipt.candidate_id,receipt.security_id,
                  receipt.arm_id,receipt.arm_code,receipt.portfolio_id,receipt.portfolio_version,
                  receipt.portfolio_sha256,receipt.execution_window_id);
            IF NOT EXISTS (
                SELECT 1
                FROM dayu_platform.shadow_ledger_transactions t
                JOIN dayu_platform.shadow_ledger_postings p USING
                    (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
                WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
                       t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
                    =(arm_cut.tenant_id,arm_cut.portfolio_id,arm_cut.portfolio_version,arm_cut.portfolio_sha256,
                      arm_cut.economic_commit_ordinal,arm_cut.economic_manifest_root_sha256,arm_cut.economic_commit_sha256)
                  AND t.transaction_kind='T1_RELEASE' AND t.effect_effect_kind='SETTLEMENT' AND t.created_at=event.created_at
                  AND p.posting_ordinal=1 AND p.account_kind='SETTLEMENT_OBLIGATION'
                  AND (p.settlement_obligation_id,p.obligation_fill_id,p.obligation_fill_ordinal,p.obligation_fill_sha256,
                       p.obligation_lot_id,p.obligation_lot_creation_sha256)
                    =(event.obligation_id,event.fill_id,event.fill_ordinal,event.fill_sha256,event.lot_id,event.lot_creation_sha256)
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            matched:=matched+1;
        END IF;
    END LOOP;
    IF matched IS DISTINCT FROM cardinality(settled_events)::bigint OR matched_pending IS DISTINCT FROM pending_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_continuation_items_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_continuation_items_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
