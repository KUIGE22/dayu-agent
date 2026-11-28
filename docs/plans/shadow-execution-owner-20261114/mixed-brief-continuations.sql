-- O42 复核原混合 Q76 及其后像，无需在 Q79/Q82 后再锁 Q48。
CREATE FUNCTION dayu_platform._read_brief_mixed_settled_kind_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.common_outcome_ledger_cuts,
    p_receipt dayu_platform.unit_arm_checkpoint_observation_receipts
) RETURNS text LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cp dayu_platform.unit_arm_continuation_checkpoints;
    invalid constant text:='OUTCOME_BRIEF_CONTINUATION_SOURCE_INVALID';
BEGIN
    SELECT x.* INTO STRICT cp FROM dayu_outcome_held.settled_stage_v2 s
    CROSS JOIN LATERAL unnest(s.checkpoints) x
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.ledger_cut_manifest_root_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.ledger_cut_manifest_root_sha256)
      AND (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
           x.execution_window_id,x.checkpoint_id,x.checkpoint_version,x.checkpoint_sha256,x.state,x.row_version)
        =(p_receipt.tenant_id,p_receipt.experiment_id,p_receipt.experiment_version,p_receipt.experiment_config_sha256,
          p_receipt.decision_batch_id,p_receipt.decision_batch_version,p_receipt.decision_batch_sha256,
          p_receipt.unit_id,p_receipt.unit_version,p_receipt.unit_sha256,p_receipt.candidate_id,p_receipt.security_id,
          p_receipt.arm_id,p_receipt.arm_code,p_receipt.portfolio_id,p_receipt.portfolio_version,p_receipt.portfolio_sha256,
          p_receipt.execution_window_id,p_receipt.checkpoint_id,p_receipt.checkpoint_version,
          p_receipt.observed_checkpoint_sha256,'SETTLED',p_receipt.observed_row_version);
    -- 原 O33 V2 验证器的只读分支重验相同 Q76、经济锚和原生 BUY/SELL 父链。
    PERFORM dayu_platform._persist_held_settled_observation_v2(p_common,p_cut,cp,false);
    -- 同一检查点和截面只接受上一调用核验的唯一 Q76。
    IF 1 IS DISTINCT FROM (
        SELECT count(*) FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
        WHERE (r.tenant_id,r.checkpoint_id,r.checkpoint_version,r.observed_at,r.created_at,r.observation_receipt_version)
            =(cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version,p_cut.cut_observed_at,p_cut.cut_observed_at,1)
    ) OR (p_receipt.observed_at,p_receipt.created_at,p_receipt.observation_receipt_version)
        IS DISTINCT FROM (p_cut.cut_observed_at,p_cut.cut_observed_at,1::bigint)
      OR cp.last_effect_kind NOT IN ('FILL','SETTLEMENT') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN cp.last_effect_kind;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_mixed_settled_kind_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_mixed_settled_kind_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $install$
DECLARE
    terminal constant regprocedure:='dayu_platform._verify_brief_terminal_observation_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)'::regprocedure;
    census constant regprocedure:='dayu_platform._read_brief_continuation_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)'::regprocedure;
    target regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='MIXED_BRIEF_CONTINUATION_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOREACH target IN ARRAY ARRAY[terminal,census] LOOP
        SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
        IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
           OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex') IS DISTINCT FROM
                (CASE WHEN target=terminal THEN '06cbe92e438ffed6463987f72c9c133bcdc69478e92da66341839445cfd1e5cf' ELSE 'c31b1ee1bda5d62242618c1656fc7cd7a8207e03f4ea67cddf39c10f7060279b' END) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        successor:=predecessor.prosrc;
        IF target=terminal THEN
            successor:=replace(successor,$before$    receipt_domain text;$before$,$after$    receipt_domain text;
    earlier_admission boolean;$after$);
            successor:=replace(successor,$before$    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e$before$,$after$    IF cp.consumption_disposition='AUDIT_ONLY_CANCELLED' THEN
        -- 取消 Q48 用同一截点的原 Q76；该槽没有经济效果，也没有 Q75 义务。
        IF (expected_kind,cp.state,cp.row_version,cp.checkpoint_sha256)
            IS DISTINCT FROM ('ADMISSION','NO_EFFECT_CLOSED',receipt.observed_row_version,receipt.observed_checkpoint_sha256) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(cut,cp);
        RETURN;
    END IF;
    -- 原 CAP Q76 可锚在完整 Q85 的较早 ADMISSION；其余路径仍核对同一个头。
    SELECT expected_kind='ADMISSION' AND EXISTS (
        SELECT 1 FROM dayu_platform.staged_unit_realized_metric_approvals_v1 a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
               a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
              cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256)
          AND a.method_bytes=dayu_platform._unit_mixed_metric_method_v1()
    ) INTO earlier_admission;
    IF earlier_admission AND cut IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(cut) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e$after$);
            successor:=replace(successor,$before$      AND (e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
        =(cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
      AND e.effect_kind=expected_kind;$before$,$after$      AND ((e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
        =(cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
        OR (earlier_admission AND e.economic_commit_ordinal BETWEEN 1 AND cut.economic_commit_ordinal-1
            AND e.created_at=cp.closed_at))
      AND e.effect_kind=expected_kind;$after$);
            successor:=replace(successor,$before$                  cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,cut.economic_commit_ordinal,
                  cut.economic_manifest_root_sha256,cut.economic_commit_sha256)$before$,$after$                  cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,effect.economic_commit_ordinal,
                  effect.economic_manifest_root_sha256,effect.economic_commit_sha256)$after$);
        ELSE
            successor:=replace(successor,$before$    cohort_root char(64);$before$,$after$    cohort_root char(64);
    mixed boolean;$after$);
            successor:=replace(successor,$before$    SELECT array_agg(c ORDER BY array_position(arms,c.arm_code::text)) INTO cuts$before$,$after$    SELECT EXISTS (
        SELECT 1 FROM dayu_platform.staged_unit_realized_metric_approvals_v1 a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
               a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
            =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
              common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256)
          AND a.method_bytes=dayu_platform._unit_mixed_metric_method_v1()
    ) INTO mixed;
    SELECT array_agg(c ORDER BY array_position(arms,c.arm_code::text)) INTO cuts$after$);
            successor:=replace(successor,$before$        PERFORM dayu_platform._verify_brief_terminal_observation_v1(arm_cut,receipt);
        IF receipt.observed_checkpoint_state='SETTLED' THEN$before$,$after$        IF mixed AND receipt.observed_checkpoint_state='SETTLED' THEN
            IF dayu_platform._read_brief_mixed_settled_kind_v1(common,arm_cut,receipt)='FILL' THEN
                -- 原生 SELL T0 的 G04 已验证，Q75 仍仅对真实 T+1 义务计数。
                CONTINUE;
            END IF;
        ELSE
            PERFORM dayu_platform._verify_brief_terminal_observation_v1(arm_cut,receipt);
        END IF;
        IF receipt.observed_checkpoint_state='SETTLED' THEN$after$);
        END IF;
        definition:=pg_get_functiondef(target);
        IF encode(sha256(convert_to(successor,'UTF8')),'hex') IS DISTINCT FROM
                (CASE WHEN target=terminal THEN 'cc1a156a4b202b20ffd661afd86f61d8fd3c6c5aec68a8939dcaace7e6538105' ELSE '4e1e6ba56b50b2aea9e289d2809f0ea888569240272ffa5a7b3ccf04301f8b64' END)
           OR length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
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
