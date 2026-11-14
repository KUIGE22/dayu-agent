-- O42 首个已验证分支。证实真正空的开放义务与失败检查点集合，缺源即关闭。
-- Q72 有开放义务时必须验证独立的历史 Q76 及原 Q09 恢复策略后才能投影。
CREATE FUNCTION dayu_platform._read_brief_continuation_items_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
    p_observed_at timestamptz
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    member dayu_platform.unit_outcomes%ROWTYPE;
    arm_cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    receipt dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    checked dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    latest record;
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
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
      AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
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
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256);

    FOR latest IN SELECT r.* FROM dayu_platform._read_brief_settlement_cut_v1(common,p_cut) r LOOP
        event:=latest.obligation_event;
        -- 当前只在所有义务均有原生 SETTLED 证据时证明开放集合为空。
        IF latest.is_open THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_OPEN_CONTINUATION_SOURCE_UNAVAILABLE';
        END IF;
        IF (event.event_kind,event.new_economic_state) IS DISTINCT FROM ('SETTLED','SETTLED')
           OR (isfinite(event.business_effective_at) AND event.business_effective_at<=p_observed_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        settled_events:=array_append(settled_events,event);
    END LOOP;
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
          AND r.observation_receipt_sha256=dayu_shadow_execution._settled_observation_hash_v1(r)
          AND r.observed_at=arm_cut.cut_observed_at AND r.created_at=arm_cut.cut_observed_at;
        IF member.eligible_observed_checkpoint_state='SETTLED' THEN
            checked:=dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(
                receipt.tenant_id,arm_cut.outcome_snapshot_id,arm_cut.outcome_snapshot_version,arm_cut.outcome_snapshot_sha256,
                arm_cut.ledger_cut_sha256,receipt.checkpoint_id,receipt.checkpoint_version);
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
        ELSIF member.eligible_observed_checkpoint_state='NO_EFFECT_CLOSED' THEN
            checked:=dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
                receipt.tenant_id,arm_cut.outcome_snapshot_id,arm_cut.outcome_snapshot_version,arm_cut.outcome_snapshot_sha256,
                arm_cut.ledger_cut_sha256,receipt.checkpoint_id,receipt.checkpoint_version);
        ELSE
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF checked IS DISTINCT FROM receipt THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    IF matched IS DISTINCT FROM cardinality(settled_events)::bigint THEN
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
