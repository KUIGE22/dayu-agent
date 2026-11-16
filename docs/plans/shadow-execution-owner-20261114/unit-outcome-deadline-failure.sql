-- O36 使用原 C9 到期失败证据。只在失败已经进入同一共同截点时写入 EXECUTION_FAILED。
CREATE FUNCTION dayu_platform._build_unit_deadline_failure_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_unit_version bigint,p_unit_hash character(64)
) RETURNS TABLE(observation dayu_platform.unit_arm_checkpoint_observation_receipts,result dayu_platform.unit_outcomes)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    u dayu_platform.quant_experiment_units%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    ev dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    source record;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    receipt_id uuid;
    invalid constant text:='UNIT_DEADLINE_FAILURE_SOURCE_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_common.snapshot_state IN ('CUT_SEALED','SEALED') AND p_common.cost_set_state='SEALED'
        AND isfinite(p_common.as_of_at) AND isfinite(p_common.cut_sealed_at)
        AND p_common.as_of_at<=p_common.cut_sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT u FROM dayu_platform.quant_experiment_units x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.unit_id,x.unit_version,x.unit_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_unit,p_unit_version,p_unit_hash)
      AND x.eligibility_result='ELIGIBLE' AND x.ineligible_reason IS NULL
      AND (x.horizon_id,x.policy_snapshot_id,x.policy_snapshot_version,x.policy_snapshot_sha256)
        =(p_common.horizon_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256);
    SELECT x.* INTO STRICT ev FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_code,x.event_kind)
        =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
          u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,
          u.candidate_id,u.security_id,'Q0','FAILED_CLOSED')
      AND x.created_at<=p_common.as_of_at AND x.business_effective_at<=p_common.as_of_at;
    SELECT x.* INTO STRICT k FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.knowledge_commit_ordinal,x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256)
        =(ev.tenant_id,ev.experiment_id,ev.experiment_version,ev.experiment_config_sha256,
          ev.knowledge_commit_ordinal,ev.knowledge_manifest_root_sha256,ev.knowledge_commit_sha256);
    SELECT x.* INTO STRICT source FROM dayu_platform._read_p09_deadline_terminal_witness_v1(ev,k) x;
    cp:=source.checkpoint;
    SELECT x.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version,
           x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,
          p_common.cost_set_sha256,p_common.evaluation_version,ev.arm_id,ev.arm_code,
          ev.portfolio_id,ev.portfolio_version,ev.portfolio_sha256)
      AND x.cut_observed_at=p_common.cut_sealed_at
      AND x.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(x)-'ledger_cut_sha256');
    IF cut IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(cut)
       OR (cp.state,cp.failure_code) IS DISTINCT FROM ('FAILED_CLOSED','SETTLEMENT_DEADLINE_EXCEEDED')
       OR NOT EXISTS (
          SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
          JOIN dayu_platform.shadow_ledger_postings p USING
            (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
          JOIN dayu_platform.shadow_projection_receipts lr
            ON (lr.tenant_id,lr.projection_receipt_id,lr.projection_receipt_version,lr.projection_receipt_sha256)
             =(ev.tenant_id,ev.lot_projection_receipt_id,ev.lot_projection_receipt_version,ev.lot_projection_receipt_sha256)
          WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
               =(cut.tenant_id,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
            AND t.economic_commit_ordinal<=cut.economic_commit_ordinal
            AND (t.transaction_kind,t.effect_effect_kind,p.posting_ordinal,p.account_kind)
                =('T1_CREATE','FILL',0,'SETTLEMENT_OBLIGATION')
            AND (p.settlement_obligation_id,p.obligation_fill_id,p.obligation_fill_ordinal,p.obligation_fill_sha256,
                 p.obligation_lot_id,p.obligation_lot_creation_sha256,p.obligation_lot_projection_receipt_id,
                 p.obligation_lot_projection_receipt_version,p.obligation_lot_projection_receipt_sha256,
                 p.obligation_lot_observed_row_version,p.obligation_lot_observed_projection_sha256)
                =(ev.obligation_id,ev.fill_id,ev.fill_ordinal,ev.fill_sha256,ev.lot_id,ev.lot_creation_sha256,
                  ev.lot_projection_receipt_id,ev.lot_projection_receipt_version,ev.lot_projection_receipt_sha256,
                  ev.lot_observed_row_version,ev.lot_observed_projection_sha256)
            AND (lr.subject_kind,lr.economic_commit_ordinal,lr.economic_manifest_root_sha256,lr.economic_commit_sha256)
                =('LOT',t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
            AND lr.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
                'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(lr),'UTF8'))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    receipt_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_OUTCOME_DEADLINE_FAILURE_RECEIPT_V1',cp.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,
        cut.outcome_snapshot_sha256,cut.ledger_cut_sha256,ev.event_sha256,k.knowledge_commit_sha256,
        (source.failure).artifact_content_sha256,(source.trace).artifact_content_sha256),1));
    observation:=ROW(cp.tenant_id,cp.experiment_id,cp.experiment_version,cp.experiment_config_sha256,
        cp.decision_batch_id,cp.decision_batch_version,cp.decision_batch_sha256,cp.unit_id,cp.unit_version,cp.unit_sha256,
        cp.candidate_id,cp.security_id,cp.arm_id,cp.arm_code,cp.portfolio_id,cp.portfolio_version,cp.portfolio_sha256,
        cp.execution_window_id,cp.checkpoint_id,cp.checkpoint_version,cp.checkpoint_sha256,cp.state,cp.failure_code,
        cp.row_version,receipt_id,1,NULL,p_common.as_of_at,p_common.cut_sealed_at
    )::dayu_platform.unit_arm_checkpoint_observation_receipts;
    observation.observation_receipt_sha256:=dayu_shadow_execution._settled_observation_hash_v1(observation);
    result:=jsonb_populate_record(NULL::dayu_platform.unit_outcomes,
        to_jsonb(u)||to_jsonb(p_common)||jsonb_build_object(
            'arm_id',cp.arm_id,'arm_code',cp.arm_code,
            'eligible_source_portfolio_id',cp.portfolio_id,'eligible_source_portfolio_version',cp.portfolio_version,
            'eligible_source_portfolio_sha256',cp.portfolio_sha256,'eligible_execution_window_id',cp.execution_window_id,
            'eligible_checkpoint_id',cp.checkpoint_id,'eligible_checkpoint_version',cp.checkpoint_version,
            'eligible_observed_checkpoint_sha256',cp.checkpoint_sha256,'eligible_observed_checkpoint_state',cp.state,
            'eligible_observed_failure_code',cp.failure_code,'eligible_observation_receipt_id',receipt_id,
            'eligible_observation_receipt_version',1,'eligible_observation_receipt_sha256',observation.observation_receipt_sha256,
            'algorithm_version',1,'itt_state','EXECUTION_FAILED','missing_reason',cp.failure_code,
            'created_at',p_common.cut_sealed_at));
    result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_DEADLINE_FAILURE_INPUT_V1',jsonb_build_array(
        cut.ledger_cut_sha256,observation.observation_receipt_sha256,ev.event_sha256,k.knowledge_commit_sha256,
        (source.failure).artifact_content_sha256,(source.trace).artifact_content_sha256,u.eligibility_receipt_sha256));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_deadline_failure_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_unit_version bigint,p_unit_hash character(64)
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE expected record;
BEGIN
    SELECT b.* INTO STRICT expected FROM dayu_platform._build_unit_deadline_failure_v1(
        p_common,p_unit,p_unit_version,p_unit_hash) b;
    IF NOT EXISTS (SELECT 1 FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
        WHERE r IS NOT DISTINCT FROM expected.observation) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_DEADLINE_FAILURE_SOURCE_INVALID';
    END IF;
    RETURN expected.result;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_deadline_failure_hash_v1(p_member dayu_platform.unit_outcomes)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_DEADLINE_FAILURE_ROW_V1',to_jsonb(p_member)-'outcome_sha256')
$body$;

CREATE FUNCTION dayu_platform.generate_unit_deadline_failure_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),p_unit uuid,p_unit_version bigint,p_unit_hash character(64)
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected record;
    outcome dayu_platform.unit_outcomes%ROWTYPE;
    stored dayu_platform.unit_outcomes%ROWTYPE;
    receipt dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    invalid constant text:='UNIT_DEADLINE_FAILURE_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='UNIT_DEADLINE_FAILURE_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state IN ('FROZEN','EVALUATED') FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT c.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE;
    SELECT b.* INTO STRICT expected
    FROM dayu_platform._build_unit_deadline_failure_v1(common,p_unit,p_unit_version,p_unit_hash) b;
    outcome:=expected.result;
    SELECT x.* INTO stored FROM dayu_platform.unit_outcomes x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.unit_id,x.unit_version,x.unit_sha256,x.arm_id,x.arm_code)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
          p_unit,p_unit_version,p_unit_hash,outcome.arm_id,outcome.arm_code);
    IF stored.unit_id IS NULL THEN
        IF common.snapshot_state<>'CUT_SEALED' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.unit_arm_checkpoint_observation_receipts SELECT (expected.observation).*
        ON CONFLICT DO NOTHING;
        outcome.created_at:=clock_timestamp();
    ELSE
        outcome.created_at:=stored.created_at;
    END IF;
    SELECT x.* INTO STRICT receipt FROM dayu_platform.unit_arm_checkpoint_observation_receipts x
    WHERE (x.tenant_id,x.observation_receipt_id,x.observation_receipt_version)
        =(p_tenant,outcome.eligible_observation_receipt_id,outcome.eligible_observation_receipt_version);
    IF receipt IS DISTINCT FROM expected.observation OR NOT isfinite(outcome.created_at)
       OR outcome.created_at<common.cut_sealed_at OR (common.sealed_at IS NOT NULL AND outcome.created_at>common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    outcome.outcome_sha256:=dayu_platform._unit_deadline_failure_hash_v1(outcome);
    IF stored.unit_id IS NULL THEN
        INSERT INTO dayu_platform.unit_outcomes AS x SELECT (outcome).* RETURNING x.* INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM outcome THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='UNIT_DEADLINE_FAILURE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._build_unit_deadline_failure_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_deadline_failure_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_deadline_failure_hash_v1(dayu_platform.unit_outcomes)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_unit_deadline_failure_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._build_unit_deadline_failure_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character),
    dayu_platform._unit_deadline_failure_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character),
    dayu_platform._unit_deadline_failure_hash_v1(dayu_platform.unit_outcomes),
    dayu_platform.generate_unit_deadline_failure_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_unit_deadline_failure_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
