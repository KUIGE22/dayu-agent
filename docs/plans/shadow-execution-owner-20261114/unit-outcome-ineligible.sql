-- O36 不可投资分支。Q12 的资格、Q13/O26 回执、O49 三臂和本臂 Q85 为唯一来源。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR pg_catalog.to_regprocedure(
           'dayu_platform._ineligible_unit_checkpoint_manifest_v1(dayu_platform.quant_experiment_units,dayu_platform.quant_decision_batches)') IS NULL
       OR 3<>(SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger t
          WHERE t.tgrelid='dayu_platform.unit_outcomes'::pg_catalog.regclass
            AND t.tgenabled='A' AND NOT t.tgisinternal
            AND (t.tgname,t.tgfoid,t.tgtype) IN (
                ('outcome_final_stage_guard_v1',
                 'dayu_platform._outcome_final_stage_guard_v1()'::pg_catalog.regprocedure,7),
                ('outcome_final_no_change_v1',
                 'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,27),
                ('outcome_final_no_truncate_v1',
                 'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,34))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='UNIT_INELIGIBLE_OUTCOME_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE FUNCTION dayu_platform._unit_ineligible_outcome_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    manifest jsonb;
    expected dayu_platform.unit_outcomes%ROWTYPE;
    invalid constant text:='UNIT_INELIGIBLE_OUTCOME_SOURCE_INVALID';
BEGIN
    IF (p_common.snapshot_state IN ('CUT_SEALED','SEALED') AND p_common.cut_sealed_at IS NOT NULL
        AND p_common.cost_set_state='SEALED' AND p_arm IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,p_unit,p_version,p_hash)
      AND (u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
        =(p_common.horizon_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND u.eligibility_result='INELIGIBLE' AND u.ineligible_reason IS NOT NULL
      AND (u.unit_state,u.last_transition_source_kind,u.row_version)=('OUTCOME_PENDING','CHECKPOINT_COMPLETION',3);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.experiment_config_sha256,
          unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256)
      AND b.ineligible_finalization_state='SEALED' AND b.ineligible_finalization_row_version=1
      AND b.ineligible_finalized_at<=p_common.cut_sealed_at;
    -- O10 的只读构造器逐行重算原 O26 双根和所有 Q48，拒绝任何缺臂或晚到。
    manifest:=dayu_platform._ineligible_unit_checkpoint_manifest_v1(unit,batch);
    IF manifest IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT x.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,
          p_common.cost_set_sha256,p_common.evaluation_version)
      AND x.arm_code=p_arm AND x.cut_observed_at=p_common.cut_sealed_at
      AND x.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(x)-'ledger_cut_sha256');
    SELECT c.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,
           c.candidate_id,c.security_id,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
        =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.experiment_config_sha256,
          unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256,unit.unit_id,unit.unit_version,unit.unit_sha256,
          unit.candidate_id,unit.security_id,cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
      AND c.state='INELIGIBLE_NO_EFFECT_CLOSED' AND c.closed_at<=cut.cut_observed_at;
    -- 三臂共享 O49 原子提交和实际关闭时间；不允许较晚的同单位第三臂补充证据。
    IF EXISTS (
        SELECT 1 FROM dayu_platform.unit_arm_continuation_checkpoints c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
               c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256)
            =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.experiment_config_sha256,
              unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256,unit.unit_id,unit.unit_version,unit.unit_sha256)
          AND c.closed_at IS DISTINCT FROM checkpoint.closed_at
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    expected:=jsonb_populate_record(NULL::dayu_platform.unit_outcomes,
        to_jsonb(unit)||to_jsonb(p_common)||jsonb_build_object(
            'arm_id',cut.arm_id,'arm_code',cut.arm_code,
            'ineligible_source_portfolio_id',checkpoint.portfolio_id,
            'ineligible_source_portfolio_version',checkpoint.portfolio_version,
            'ineligible_source_portfolio_sha256',checkpoint.portfolio_sha256,
            'ineligible_checkpoint_id',checkpoint.checkpoint_id,
            'ineligible_checkpoint_version',checkpoint.checkpoint_version,
            'ineligible_checkpoint_sha256',checkpoint.checkpoint_sha256,
            'ineligible_finalization_receipt_id',checkpoint.ineligible_finalization_receipt_id,
            'ineligible_finalization_receipt_version',checkpoint.ineligible_finalization_receipt_version,
            'ineligible_finalization_receipt_sha256',checkpoint.ineligible_finalization_receipt_sha256,
            'ineligible_treatment_root_sha256',checkpoint.ineligible_treatment_root_sha256,
            'ineligible_proposal_line_root_sha256',checkpoint.ineligible_proposal_line_root_sha256,
            'algorithm_version',1,'itt_state','INELIGIBLE_WITH_REASON','missing_reason',unit.ineligible_reason,
            'created_at',cut.cut_observed_at));
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_OUTCOME_INELIGIBLE_INPUT_V1',jsonb_build_array(
        cut.ledger_cut_sha256,p_common.evaluation_policy_sha256,unit.transition_source_manifest_sha256,
        unit.eligibility_receipt_id,unit.eligibility_receipt_version,unit.eligibility_receipt_sha256,unit.ineligible_reason,
        checkpoint.checkpoint_id,checkpoint.checkpoint_version,checkpoint.checkpoint_sha256,manifest,expected.algorithm_version));
    RETURN expected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_ineligible_outcome_hash_v1(p_row dayu_platform.unit_outcomes)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_OUTCOME_INELIGIBLE_ROW_V1',to_jsonb(p_row)-'outcome_sha256');
$body$;

CREATE FUNCTION dayu_platform.generate_ineligible_unit_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),
    p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    expected dayu_platform.unit_outcomes%ROWTYPE;
    stored dayu_platform.unit_outcomes%ROWTYPE;
    not_before timestamptz;
    invalid constant text:='UNIT_INELIGIBLE_OUTCOME_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='UNIT_INELIGIBLE_OUTCOME_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_version,p_hash);
    -- 与 O10 的 Q10→Q13→Q12 顺序一致。O33 亦先在同一 Q10 串行。
    PERFORM 1 FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.experiment_config_sha256,
          unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256) FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM 1 FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_version,p_hash) FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    expected:=dayu_platform._unit_ineligible_outcome_expected_v1(common,p_unit,p_version,p_hash,p_arm);
    not_before:=expected.created_at;
    SELECT o.* INTO stored FROM dayu_platform.unit_outcomes o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
           o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,o.unit_sha256,
           o.candidate_id,o.security_id,o.arm_id,o.arm_code,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,
           o.horizon_id,o.cost_cutoff_at,o.cost_set_id,o.cost_set_version,o.cost_set_sha256,o.evaluation_version)
        =(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
          expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,expected.unit_id,
          expected.unit_version,expected.unit_sha256,expected.candidate_id,expected.security_id,expected.arm_id,expected.arm_code,
          expected.outcome_snapshot_id,expected.outcome_snapshot_version,expected.outcome_snapshot_sha256,
          expected.horizon_id,expected.cost_cutoff_at,expected.cost_set_id,expected.cost_set_version,
          expected.cost_set_sha256,expected.evaluation_version);
    IF FOUND THEN
        expected.created_at:=stored.created_at;
    ELSIF (common.snapshot_state,common.row_version)=('CUT_SEALED',1) THEN
        expected.created_at:=clock_timestamp();
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF NOT isfinite(expected.created_at) OR expected.created_at<not_before
       OR (common.sealed_at IS NOT NULL AND expected.created_at>common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.outcome_sha256:=dayu_platform._unit_ineligible_outcome_hash_v1(expected);
    IF stored.tenant_id IS NULL THEN
        INSERT INTO dayu_platform.unit_outcomes SELECT (expected).* RETURNING * INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='UNIT_INELIGIBLE_OUTCOME_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._unit_ineligible_outcome_expected_v1(
    dayu_platform.common_outcome_snapshots,uuid,bigint,character,text) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_ineligible_outcome_hash_v1(dayu_platform.unit_outcomes) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_ineligible_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._unit_ineligible_outcome_expected_v1(
    dayu_platform.common_outcome_snapshots,uuid,bigint,character,text),
    dayu_platform._unit_ineligible_outcome_hash_v1(dayu_platform.unit_outcomes),
    dayu_platform.generate_ineligible_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_ineligible_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    TO dayu_platform_system_executor;
GRANT INSERT ON dayu_platform.unit_outcomes TO dayu_platform_function_owner;
