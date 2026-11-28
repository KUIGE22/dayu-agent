-- O42 captures the immutable Q48 observation at the Q85 and Q78/Q75 cut. Subsequent reads never acquire Q48/Q79.
CREATE FUNCTION dayu_platform._observe_brief_pending_checkpoint_v1(
    p_common dayu_platform.common_outcome_snapshots,p_knowledge_cut dayu_platform.settlement_knowledge_commits,
    p_obligation uuid
) RETURNS dayu_platform.unit_arm_checkpoint_observation_receipts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    a dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    observed dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    retained dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    kh dayu_platform.settlement_knowledge_heads%ROWTYPE;
    delegated record;
    delegated_checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    delegated_before dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    receipt_id uuid;
    invalid constant text:='BRIEF_PENDING_CHECKPOINT_OBSERVATION_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT (r.obligation_event).* INTO STRICT e
    FROM dayu_platform._read_brief_settlement_cut_v1(p_common,p_knowledge_cut) r
    WHERE (r.obligation_event).obligation_id=p_obligation AND r.is_open;
    IF (e.arm_code='Q0' AND e.continuation_generation=0 AND e.new_economic_state='PENDING_T1'
        AND ROW(e.event_ordinal,e.event_kind,e.new_enqueue_state) IN
            (ROW(0::bigint,'CREATED','PENDING'),ROW(1::bigint,'ENQUEUE_CONFIRMED','CONFIRMED'))
        AND isfinite(p_common.as_of_at) AND e.created_at<=p_common.as_of_at
        AND p_common.as_of_at<=p_common.cut_sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT a FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version,
           c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version,
          e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
      AND c.cut_observed_at=p_common.cut_sealed_at AND c.created_at=p_common.cut_sealed_at
      AND c.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(c)-'ledger_cut_sha256');
    IF a IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(a) OR NOT EXISTS (
        SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
        JOIN dayu_platform.shadow_ledger_postings p USING
            (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
        JOIN dayu_platform.shadow_projection_receipts lr
          ON (lr.tenant_id,lr.projection_receipt_id,lr.projection_receipt_version,lr.projection_receipt_sha256)
           =(e.tenant_id,e.lot_projection_receipt_id,e.lot_projection_receipt_version,e.lot_projection_receipt_sha256)
        WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
               t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
            =(a.tenant_id,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
              a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256)
          AND (t.transaction_kind,t.effect_effect_kind,p.posting_ordinal,p.account_kind)=('T1_CREATE','FILL',0,'SETTLEMENT_OBLIGATION')
          AND (p.settlement_obligation_id,p.obligation_fill_id,p.obligation_fill_ordinal,p.obligation_fill_sha256,
               p.obligation_lot_id,p.obligation_lot_creation_sha256,p.obligation_lot_projection_receipt_id,
               p.obligation_lot_projection_receipt_version,p.obligation_lot_projection_receipt_sha256,
               p.obligation_lot_observed_row_version,p.obligation_lot_observed_projection_sha256)
            =(e.obligation_id,e.fill_id,e.fill_ordinal,e.fill_sha256,e.lot_id,e.lot_creation_sha256,
              e.lot_projection_receipt_id,e.lot_projection_receipt_version,e.lot_projection_receipt_sha256,
              e.lot_observed_row_version,e.lot_observed_projection_sha256)
          AND (lr.subject_kind,lr.economic_commit_ordinal,lr.economic_manifest_root_sha256,lr.economic_commit_sha256)
            =('LOT',a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256)
          AND lr.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
              'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(lr),'UTF8'))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    receipt_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_BRIEF_PENDING_CHECKPOINT_RECEIPT_ID_V1',e.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version,
        a.outcome_snapshot_sha256,a.ledger_cut_sha256,p_knowledge_cut.knowledge_commit_ordinal,
        p_knowledge_cut.knowledge_commit_sha256,e.obligation_id,e.event_ordinal,e.event_sha256),1));
    SELECT r.* INTO retained FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
    WHERE (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version)=(e.tenant_id,receipt_id,1);
    -- A SEALED Q56 already names the exact older Q76. Resolve the receipt's
    -- original knowledge ordinal against the bounded prefix on this same Q75 event.
    IF retained.observation_receipt_id IS NULL AND p_common.snapshot_state='SEALED' THEN
        SELECT r.* INTO STRICT retained FROM dayu_platform.unit_outcomes u
        JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r
          ON (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
           =(u.tenant_id,u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,u.eligible_observation_receipt_sha256)
        WHERE (u.tenant_id,u.outcome_snapshot_id,u.outcome_snapshot_version,u.outcome_snapshot_sha256,
               u.unit_id,u.unit_version,u.unit_sha256,u.arm_id,u.arm_code)
            =(e.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256,
               e.unit_id,e.unit_version,e.unit_sha256,e.arm_id,e.arm_code)
          AND u.eligible_observed_checkpoint_state='SETTLEMENT_DELEGATED'
          AND EXISTS (
              SELECT 1 FROM dayu_platform.settlement_knowledge_commits k
              WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
                  =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
                AND k.knowledge_commit_ordinal BETWEEN e.knowledge_commit_ordinal AND p_knowledge_cut.knowledge_commit_ordinal
                AND r.observation_receipt_id=dayu_platform._economic_uuid_v1_internal(
                    dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                        'DAYU_BRIEF_PENDING_CHECKPOINT_RECEIPT_ID_V1',e.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version,
                        a.outcome_snapshot_sha256,a.ledger_cut_sha256,k.knowledge_commit_ordinal,k.knowledge_commit_sha256,
                        e.obligation_id,e.event_ordinal,e.event_sha256),1))
          );
    END IF;
    IF e.new_enqueue_state='CONFIRMED' AND to_regclass('dayu_shadow_execution.settlement_delegation_receipts_v1') IS NOT NULL THEN
        SELECT d.* INTO delegated FROM dayu_shadow_execution.settlement_delegation_receipts_v1 d
        WHERE (d.tenant_id,d.obligation_id)=(e.tenant_id,e.obligation_id);
        IF delegated.tenant_id IS NOT NULL THEN
            delegated_before:=delegated.checkpoint_before;
            delegated_checkpoint:=delegated.checkpoint_after;
            IF (delegated.job_run_id,delegated.request_identity_sha256,delegated.request_receipt_id,
                   delegated.request_receipt_version,delegated.request_receipt_sha256,delegated.confirmation_event_sha256)
                IS DISTINCT FROM (e.job_run_id,e.continuation_request_identity_sha256,e.job_request_receipt_id,
                   e.job_request_receipt_version,e.job_request_receipt_sha256,e.event_sha256)
               OR (delegated_before.state,delegated_checkpoint.state) IS DISTINCT FROM
                   ('FILLED_SETTLEMENT_PENDING','SETTLEMENT_DELEGATED')
               OR delegated_before.closed_at IS NOT NULL OR delegated_checkpoint.failure_code IS NOT NULL
               OR isfinite(delegated_checkpoint.closed_at) IS NOT TRUE OR delegated_checkpoint.closed_at<e.created_at
               OR delegated_checkpoint.closed_at>=e.deadline_at
               OR delegated_before.checkpoint_sha256 IS DISTINCT FROM
                   dayu_platform._normal_settlement_q048_hash_v1_internal(delegated_before)
               OR delegated_checkpoint.checkpoint_sha256 IS DISTINCT FROM
                   dayu_platform._normal_settlement_q048_hash_v1_internal(delegated_checkpoint)
               OR delegated_checkpoint.row_version IS DISTINCT FROM delegated_before.row_version+1
               OR (to_jsonb(delegated_before)-ARRAY['state','row_version','closed_at','checkpoint_sha256'])
                   IS DISTINCT FROM
                   (to_jsonb(delegated_checkpoint)-ARRAY['state','row_version','closed_at','checkpoint_sha256']) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
    END IF;
    IF retained.observation_receipt_id IS NOT NULL THEN
        IF (retained.experiment_id,retained.experiment_version,retained.experiment_config_sha256,
              retained.decision_batch_id,retained.decision_batch_version,retained.decision_batch_sha256,
              retained.unit_id,retained.unit_version,retained.unit_sha256,retained.candidate_id,retained.security_id,
              retained.arm_id,retained.arm_code,retained.portfolio_id,retained.portfolio_version,retained.portfolio_sha256,
              retained.execution_window_id,retained.observed_at,retained.created_at,retained.observed_checkpoint_state)
            IS DISTINCT FROM (e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
              e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.arm_id,e.arm_code,
              e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.execution_window_id,
              p_common.as_of_at,p_common.cut_sealed_at,retained.observed_checkpoint_state)
           OR retained.observed_checkpoint_state NOT IN ('FILLED_SETTLEMENT_PENDING','SETTLEMENT_DELEGATED')
           OR (retained.observed_checkpoint_state='SETTLEMENT_DELEGATED' AND
               (e.new_enqueue_state='CONFIRMED' AND delegated_checkpoint.closed_at<=p_common.as_of_at
                AND (retained.checkpoint_id,retained.checkpoint_version,retained.observed_checkpoint_sha256,
                     retained.observed_row_version)=(delegated_checkpoint.checkpoint_id,delegated_checkpoint.checkpoint_version,
                     delegated_checkpoint.checkpoint_sha256,delegated_checkpoint.row_version)) IS NOT TRUE)
           OR retained.observed_failure_code IS NOT NULL
           OR retained.observation_receipt_sha256 IS DISTINCT FROM dayu_shadow_execution._settled_observation_hash_v1(retained) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN retained;
    END IF;
    IF p_common.snapshot_state<>'CUT_SEALED'
       OR a.cut_transaction_snapshot_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text::bigint THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_PENDING_CHECKPOINT_HISTORICAL_RECEIPT_UNAVAILABLE';
    END IF;

    -- O33 already holds Q15. Never wait while acquiring original O15's earlier Q48/Q79 locks.
    SELECT c.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,
           c.candidate_id,c.security_id,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,
           c.execution_window_id)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
          e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,
          e.candidate_id,e.security_id,e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256,
          e.execution_window_id)
      AND c.failure_code IS NULL
      AND ((c.state='FILLED_SETTLEMENT_PENDING' AND c.closed_at IS NULL)
        OR (c.state='SETTLEMENT_DELEGATED' AND e.new_enqueue_state='CONFIRMED'
            AND c.closed_at<=p_common.as_of_at AND c IS NOT DISTINCT FROM delegated_checkpoint))
      AND c.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(c) FOR UPDATE NOWAIT;
    PERFORM 1 FROM dayu_platform.settlement_knowledge_heads x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256) FOR UPDATE NOWAIT;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    kh:=dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256);
    IF (kh.head_knowledge_commit_ordinal,kh.head_knowledge_manifest_root_sha256,kh.head_knowledge_commit_sha256)
       IS DISTINCT FROM (p_knowledge_cut.knowledge_commit_ordinal,p_knowledge_cut.knowledge_manifest_root_sha256,
                        p_knowledge_cut.knowledge_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_PENDING_CHECKPOINT_RETRY';
    END IF;
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.obligation_id)=(e.tenant_id,e.obligation_id);
    IF (ob.economic_state,ob.enqueue_state,ob.row_version,ob.continuation_sha256)
        IS DISTINCT FROM (e.new_economic_state,e.new_enqueue_state,e.new_row_version,e.new_continuation_sha256)
       OR ob.continuation_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q021_hash_v1_internal(ob)
       OR (cp.last_effect_kind,cp.last_effect_ordinal,cp.last_effect_bundle_id,cp.last_effect_bundle_version,cp.last_effect_bundle_sha256)
        IS DISTINCT FROM
           (ob.created_effect_kind,ob.created_effect_ordinal,ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    observed:=ROW(cp.tenant_id,cp.experiment_id,cp.experiment_version,cp.experiment_config_sha256,
        cp.decision_batch_id,cp.decision_batch_version,cp.decision_batch_sha256,cp.unit_id,cp.unit_version,cp.unit_sha256,
        cp.candidate_id,cp.security_id,cp.arm_id,cp.arm_code,cp.portfolio_id,cp.portfolio_version,cp.portfolio_sha256,
        cp.execution_window_id,cp.checkpoint_id,cp.checkpoint_version,cp.checkpoint_sha256,cp.state,cp.failure_code,
        cp.row_version,receipt_id,1,NULL,p_common.as_of_at,p_common.cut_sealed_at
    )::dayu_platform.unit_arm_checkpoint_observation_receipts;
    observed.observation_receipt_sha256:=dayu_shadow_execution._settled_observation_hash_v1(observed);
    INSERT INTO dayu_platform.unit_arm_checkpoint_observation_receipts AS r
    SELECT (observed).* RETURNING r.* INTO STRICT retained;
    IF retained IS DISTINCT FROM observed THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_PENDING_CHECKPOINT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._observe_brief_pending_checkpoint_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,uuid)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._observe_brief_pending_checkpoint_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER brief_pending_checkpoint_receipt_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.unit_arm_checkpoint_observation_receipts FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER brief_pending_checkpoint_receipt_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.unit_arm_checkpoint_observation_receipts FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts ENABLE ALWAYS TRIGGER brief_pending_checkpoint_receipt_no_change_v1;
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts ENABLE ALWAYS TRIGGER brief_pending_checkpoint_receipt_no_truncate_v1;
