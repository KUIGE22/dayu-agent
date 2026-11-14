-- O36 staged owner for eligible units with authenticated Q67 missing evidence.
-- A supported research-terminal Q76 is bound to one exact arm cut, including its deterministic receipt ID.
CREATE FUNCTION dayu_platform._unit_missing_outcome_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    u dayu_platform.quant_experiment_units%ROWTYPE;
    c dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    f dayu_platform.common_forward_return_snapshots%ROWTYPE;
    o dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    result dayu_platform.unit_outcomes%ROWTYPE;
    observation_domain text;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    obligation uuid;
    knowledge_ordinal bigint;
    missing_reason text;
    first_possible_at timestamptz;
    proof jsonb;
    invalid constant text:='UNIT_MISSING_OUTCOME_SOURCE_INVALID';
BEGIN
    IF p_common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR p_common.cut_sealed_at IS NULL
       OR p_common.cost_set_state<>'SEALED'
       OR (p_arm IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT u FROM dayu_platform.quant_experiment_units x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.unit_id,x.unit_version,x.unit_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,p_unit,p_version,p_hash)
      AND x.eligibility_result='ELIGIBLE' AND x.ineligible_reason IS NULL
      AND (x.horizon_id,x.policy_snapshot_id,x.policy_snapshot_version,x.policy_snapshot_sha256)
        =(p_common.horizon_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256);
    SELECT x.* INTO STRICT c FROM dayu_platform.common_outcome_ledger_cuts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version)
      AND x.arm_code=p_arm AND x.cut_observed_at=p_common.cut_sealed_at
      AND x.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(x)-'ledger_cut_sha256');
    observation_domain:=CASE WHEN p_arm='Q0' THEN 'DAYU_SETTLED_CHECKPOINT_CUT_ID_V1'
        ELSE 'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1' END;
    SELECT x.* INTO STRICT o FROM dayu_platform.unit_arm_checkpoint_observation_receipts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
          u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,
          u.candidate_id,u.security_id,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
      AND (x.observed_at,x.created_at,x.observation_receipt_version)=(
           CASE WHEN x.observed_checkpoint_state='SETTLEMENT_DELEGATED' THEN p_common.as_of_at ELSE c.cut_observed_at END,
           c.cut_observed_at,1)
      AND x.observed_failure_code IS NULL
      AND (x.observed_checkpoint_state=CASE WHEN p_arm='Q0' THEN 'SETTLED' ELSE 'NO_EFFECT_CLOSED' END
           OR (p_arm='Q0' AND x.observed_checkpoint_state='SETTLEMENT_DELEGATED'))
      AND x.observation_receipt_sha256=dayu_shadow_execution._settled_observation_hash_v1(x)
      AND (x.observed_checkpoint_state='SETTLEMENT_DELEGATED' OR
          x.observation_receipt_id=dayu_platform._economic_uuid_v1_internal(
          dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
              observation_domain,c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,
              c.ledger_cut_sha256,x.checkpoint_id,x.checkpoint_version),1)));
    IF o.observed_checkpoint_state='SETTLEMENT_DELEGATED' THEN
        -- The receipt ID binds the exact knowledge commit; never choose the
        -- current head or infer its historical identity from timestamps.
        SELECT x.obligation_id,y.knowledge_commit_ordinal INTO STRICT obligation,knowledge_ordinal
        FROM dayu_platform.shadow_settlement_obligation_events x
        JOIN dayu_platform.settlement_knowledge_commits y USING
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
               x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
               x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
               x.portfolio_sha256,x.execution_window_id)
            =(o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
              o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,
              o.unit_sha256,o.candidate_id,o.security_id,o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,
              o.portfolio_sha256,o.execution_window_id)
          AND x.event_kind='ENQUEUE_CONFIRMED'
          AND y.knowledge_commit_ordinal>=x.knowledge_commit_ordinal
          AND o.observation_receipt_id=dayu_platform._economic_uuid_v1_internal(
              dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                  'DAYU_BRIEF_PENDING_CHECKPOINT_RECEIPT_ID_V1',x.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,
                  c.outcome_snapshot_sha256,c.ledger_cut_sha256,y.knowledge_commit_ordinal,y.knowledge_commit_sha256,
                  x.obligation_id,x.event_ordinal,x.event_sha256),1));
        SELECT y.* INTO STRICT k FROM dayu_platform.settlement_knowledge_commits y
        WHERE (y.tenant_id,y.experiment_id,y.experiment_version,y.experiment_config_sha256,y.knowledge_commit_ordinal)
            =(o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,knowledge_ordinal);
        IF o IS DISTINCT FROM dayu_platform._observe_brief_pending_checkpoint_v1(p_common,k,obligation) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        missing_reason:='SETTLEMENT_PENDING_AT_CUT';
        first_possible_at:=o.created_at;
        proof:=jsonb_build_array(obligation,k.knowledge_commit_ordinal,
            k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,missing_reason);
    ELSE
        SELECT x.* INTO STRICT f FROM dayu_platform.common_forward_return_snapshots x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
               x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
               x.candidate_id,x.security_id,x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
               x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version,
               x.evaluation_policy_sha256)
            =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
              u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,
              u.candidate_id,u.security_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
              p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,
              p_common.evaluation_version,p_common.evaluation_policy_sha256)
          AND x.state='SEALED' AND x.row_version=1 AND x.missing_reason='FORWARD_SOURCE_ABSENT'
          AND x.sealed_at=x.created_at AND x.sealed_at>=c.cut_observed_at
          AND (x.observation_start_at,x.observation_end_at,x.timezone_name,x.return_method_version,
               x.calendar_snapshot_sha256,x.market_snapshot_sha256,x.corporate_action_snapshot_sha256,x.fx_snapshot_sha256)
            =(p_common.return_observation_start_at,p_common.return_observation_end_at,p_common.return_anchor_timezone,p_common.return_method_version,
              p_common.calendar_snapshot_sha256,p_common.market_snapshot_sha256,p_common.corporate_action_snapshot_sha256,p_common.fx_snapshot_sha256)
          AND x.forward_snapshot_sha256=dayu_platform._common_forward_snapshot_hash_v1(x);
        missing_reason:=f.missing_reason;
        first_possible_at:=f.sealed_at;
        proof:=jsonb_build_array(f.forward_snapshot_id,f.forward_snapshot_version,f.forward_snapshot_sha256);
    END IF;

    result:=jsonb_populate_record(NULL::dayu_platform.unit_outcomes,
        to_jsonb(u)||to_jsonb(p_common)||jsonb_build_object(
            'arm_id',c.arm_id,'arm_code',c.arm_code,
            'eligible_source_portfolio_id',o.portfolio_id,'eligible_source_portfolio_version',o.portfolio_version,
            'eligible_source_portfolio_sha256',o.portfolio_sha256,'eligible_execution_window_id',o.execution_window_id,
            'eligible_checkpoint_id',o.checkpoint_id,'eligible_checkpoint_version',o.checkpoint_version,
            'eligible_observed_checkpoint_sha256',o.observed_checkpoint_sha256,'eligible_observed_checkpoint_state',o.observed_checkpoint_state,
            'eligible_observed_failure_code',o.observed_failure_code,'eligible_observation_receipt_id',o.observation_receipt_id,
            'eligible_observation_receipt_version',o.observation_receipt_version,'eligible_observation_receipt_sha256',o.observation_receipt_sha256,
            'algorithm_version',1,'itt_state','OUTCOME_MISSING','missing_reason',missing_reason,'created_at',first_possible_at));
    result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_OUTCOME_MISSING_INPUT_V1',jsonb_build_array(
        c.ledger_cut_sha256,o.observation_receipt_id,o.observation_receipt_version,o.observation_receipt_sha256)
        ||proof||jsonb_build_array(
        u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256,result.algorithm_version));
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_missing_outcome_hash_v1(p_row dayu_platform.unit_outcomes)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_OUTCOME_MISSING_ROW_V1',to_jsonb(p_row)-'outcome_sha256')
$body$;

CREATE FUNCTION dayu_platform.generate_unit_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),
    p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.unit_outcomes%ROWTYPE;
    first_possible_at timestamptz;
    stored dayu_platform.unit_outcomes%ROWTYPE;
    invalid constant text:='UNIT_MISSING_OUTCOME_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='UNIT_MISSING_OUTCOME_REQUIRES_REPEATABLE_READ';
    END IF;
    -- Q10 first: serialize with O33's exact authority mutation guard before Q53.
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    expected:=dayu_platform._unit_missing_outcome_expected_v1(common,p_unit,p_version,p_hash,p_arm);
    first_possible_at:=expected.created_at;
    SELECT x.* INTO stored FROM dayu_platform.unit_outcomes x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version)
        =(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
          expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,expected.unit_id,expected.unit_version,
          expected.unit_sha256,expected.candidate_id,expected.security_id,expected.arm_id,expected.arm_code,expected.outcome_snapshot_id,
          expected.outcome_snapshot_version,expected.outcome_snapshot_sha256,expected.horizon_id,expected.cost_cutoff_at,expected.cost_set_id,
          expected.cost_set_version,expected.cost_set_sha256,expected.evaluation_version);
    IF FOUND THEN
        expected.created_at:=stored.created_at;
        expected.outcome_sha256:=dayu_platform._unit_missing_outcome_hash_v1(expected);
        IF stored IS DISTINCT FROM expected OR NOT isfinite(stored.created_at) OR stored.created_at<first_possible_at
           OR (common.sealed_at IS NOT NULL AND stored.created_at>common.sealed_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN stored;
    END IF;
    IF common.snapshot_state<>'CUT_SEALED' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.created_at:=clock_timestamp();
    IF NOT isfinite(expected.created_at) OR expected.created_at<first_possible_at THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.outcome_sha256:=dayu_platform._unit_missing_outcome_hash_v1(expected);
    INSERT INTO dayu_platform.unit_outcomes AS x SELECT (expected).* RETURNING x.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._unit_missing_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_missing_outcome_hash_v1(dayu_platform.unit_outcomes) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._unit_missing_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text),
    dayu_platform._unit_missing_outcome_hash_v1(dayu_platform.unit_outcomes),
    dayu_platform.generate_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    TO dayu_platform_system_executor;
GRANT INSERT ON dayu_platform.unit_outcomes TO dayu_platform_function_owner;

CREATE TRIGGER unit_outcome_observation_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.unit_arm_checkpoint_observation_receipts FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER unit_outcome_observation_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.unit_arm_checkpoint_observation_receipts FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts ENABLE ALWAYS TRIGGER unit_outcome_observation_no_change_v1;
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts ENABLE ALWAYS TRIGGER unit_outcome_observation_no_truncate_v1;
