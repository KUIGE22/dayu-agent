-- O49 phase 1. Immutable Q12 eligibility and the three exact sealed arm
-- baselines are the only inputs. No proposal, checkpoint, or economic writes.
CREATE FUNCTION dayu_platform._ineligible_treatment_hash_v1(p_row dayu_platform.treatment_lines)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'content',to_jsonb(p_row)-ARRAY['created_at','treatment_line_sha256'],
        'domain','dayu.u21.treatment-content','version',1),1)),'hex');
$body$;

CREATE FUNCTION dayu_platform.materialize_ineligible_treatment_lines_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash character(64)
) RETURNS SETOF dayu_platform.treatment_lines
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    baseline dayu_platform.baseline_allocation_lines%ROWTYPE;
    baseline_parent dayu_platform.baseline_allocation_batches%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    arm dayu_platform.quant_experiment_arms%ROWTYPE;
    kept dayu_platform.treatment_lines[];
    derived dayu_platform.treatment_lines[]:=ARRAY[]::dayu_platform.treatment_lines[];
    expected dayu_platform.treatment_lines%ROWTYPE;
    stamp timestamptz;
    lower_time timestamptz;
    code text;
    invalid constant text:='INELIGIBLE_TREATMENT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='INELIGIBLE_TREATMENT_REQUIRES_REPEATABLE_READ';
    END IF;
    -- Match O10/O26: serialize the experiment, exact batch and unit before
    -- locking the arm and baseline parents in canonical Q0/A1/A2 order.
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash)
    FOR UPDATE;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash) FOR UPDATE;
    IF (experiment.state IN ('ADMITTED','RUNNING','FROZEN','EVALUATED')
        AND batch.input_state IN ('INPUT_COMPLETE','FROZEN') AND batch.ineligible_unit_count>0
        AND unit.unit_state IN ('INELIGIBLE','DECIDED','OUTCOME_PENDING','EVALUATED')
        AND unit.eligibility_result='INELIGIBLE' AND unit.ineligible_reason IS NOT NULL
        AND (unit.horizon_id,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
            =(experiment.horizon_id,experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256))
        IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,s.unit_id,s.unit_version,s.unit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              p_unit,p_unit_version,p_unit_hash)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='INELIGIBLE_CONTINUATION_PROVIDER_PATH_INVALID';
    END IF;
    SELECT array_agg(t ORDER BY array_position(ARRAY['Q0','A1','A2'],t.arm_code::text)),min(t.created_at)
    INTO kept,stamp FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,t.unit_id,t.unit_version,t.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash);
    IF kept IS NULL AND (batch.ineligible_finalization_state<>'DRAFT'
          OR experiment.state NOT IN ('ADMITTED','RUNNING') OR unit.unit_state NOT IN ('INELIGIBLE','DECIDED')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='INELIGIBLE_BATCH_FINALIZATION_INVALID';
    END IF;
    IF kept IS NOT NULL AND (cardinality(kept)<>3 OR NOT isfinite(stamp)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='INELIGIBLE_TREATMENT_REPLAY_CONFLICT';
    END IF;

    lower_time:=greatest(unit.created_at,batch.created_at);
    FOREACH code IN ARRAY ARRAY['Q0','A1','A2'] LOOP
        SELECT a.* INTO STRICT arm FROM dayu_platform.quant_experiment_arms a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,code) FOR SHARE;
        SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,arm.arm_id,arm.arm_code)
          AND CASE WHEN kept IS NULL THEN p.state='OPEN' ELSE EXISTS (
              SELECT 1 FROM unnest(kept) t WHERE (t.arm_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
                  =(p.arm_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
          ) END FOR SHARE;
        SELECT b.* INTO STRICT baseline_parent FROM dayu_platform.baseline_allocation_batches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
               b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
               b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256,
              unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
          AND b.state='SEALED' AND b.sealed_at IS NOT NULL AND b.expected_line_count=batch.expected_unit_count FOR SHARE;
        SELECT l.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
               l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
               l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
               l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,
               l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256,
              baseline_parent.baseline_allocation_batch_id,baseline_parent.baseline_version,baseline_parent.baseline_sha256,
              unit.unit_id,unit.unit_version,unit.unit_sha256,unit.candidate_id,unit.security_id) FOR SHARE;
        IF ROW(baseline.eligibility_disposition,baseline.ineligible_reason,baseline.eligibility_policy_version,
               baseline.eligibility_policy_sha256,baseline.eligibility_input_sha256,baseline.eligibility_receipt_id,
               baseline.eligibility_receipt_version,baseline.eligibility_receipt_sha256)
           IS DISTINCT FROM ROW(unit.eligibility_result,unit.ineligible_reason,unit.eligibility_policy_version,
               unit.eligibility_policy_sha256,unit.eligibility_input_sha256,unit.eligibility_receipt_id,
               unit.eligibility_receipt_version,unit.eligibility_receipt_sha256)
           OR ROW(baseline.baseline_target_quantity,baseline.delta_quantity,baseline.side,baseline.risk_direction,
                  baseline.required_cash_minor,baseline.no_trade_reason)
              IS DISTINCT FROM ROW(baseline.current_quantity,0::numeric,'HOLD','NEUTRAL',0::numeric,'UNIT_INELIGIBLE')
           OR baseline.created_at>baseline_parent.sealed_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        lower_time:=greatest(lower_time,baseline_parent.sealed_at);
        expected:=jsonb_populate_record(NULL::dayu_platform.treatment_lines,
            to_jsonb(baseline)||jsonb_build_object(
                'baseline_line_ordinal',baseline.line_ordinal,'baseline_line_sha256',baseline.line_sha256,
                'treatment_line_version',1,'treated_target_quantity',baseline.current_quantity,
                'treatment_reason','INELIGIBLE','closed_reason','UNIT_INELIGIBLE','created_at',NULL));
        expected.treatment_line_id:=dayu_platform._economic_uuid_v1_internal(
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_O49_INELIGIBLE_TREATMENT_V1',
                to_jsonb(expected)-ARRAY['created_at','treatment_line_id','treatment_line_sha256']),1));
        expected.treatment_line_sha256:=dayu_platform._ineligible_treatment_hash_v1(expected);
        derived:=array_append(derived,expected);
    END LOOP;

    IF kept IS NULL THEN stamp:=clock_timestamp(); END IF;
    IF NOT isfinite(stamp) OR stamp<lower_time THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(jsonb_populate_record(t,jsonb_build_object('created_at',stamp))
                     ORDER BY array_position(ARRAY['Q0','A1','A2'],t.arm_code::text))
    INTO derived FROM unnest(derived) t;
    IF kept IS NULL THEN
        WITH written AS (
            INSERT INTO dayu_platform.treatment_lines SELECT t.* FROM unnest(derived) t RETURNING *
        )
        SELECT array_agg(w ORDER BY array_position(ARRAY['Q0','A1','A2'],w.arm_code::text))
        INTO kept FROM written w;
    END IF;
    IF kept IS DISTINCT FROM derived THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='INELIGIBLE_TREATMENT_REPLAY_CONFLICT';
    END IF;
    RETURN QUERY SELECT t.* FROM unnest(derived) t;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='INELIGIBLE_TREATMENT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._ineligible_treatment_hash_v1(dayu_platform.treatment_lines)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.materialize_ineligible_treatment_lines_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._ineligible_treatment_hash_v1(dayu_platform.treatment_lines),
    dayu_platform.materialize_ineligible_treatment_lines_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.materialize_ineligible_treatment_lines_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
-- PostgreSQL's row-lock ACL requires UPDATE on some column. The only
-- new source UPDATE grant is a creation timestamp that the guards reject.
GRANT SELECT,UPDATE (created_at) ON dayu_platform.quant_experiments,dayu_platform.quant_decision_batches,
    dayu_platform.quant_experiment_units,dayu_platform.quant_experiment_arms,dayu_platform.shadow_portfolios,
    dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;
DO $source_locks$
DECLARE
    relation regclass;
BEGIN
    FOREACH relation IN ARRAY ARRAY[
        'dayu_platform.quant_experiments'::regclass,'dayu_platform.quant_decision_batches'::regclass,
        'dayu_platform.quant_experiment_units'::regclass,'dayu_platform.quant_experiment_arms'::regclass,
        'dayu_platform.shadow_portfolios'::regclass,'dayu_platform.baseline_allocation_batches'::regclass,
        'dayu_platform.baseline_allocation_lines'::regclass
    ] LOOP
        EXECUTE format('CREATE TRIGGER ineligible_treatment_source_stamp_v1 BEFORE UPDATE OF created_at ON %s
            FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER ineligible_treatment_source_stamp_v1',relation);
    END LOOP;
END;
$source_locks$;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256)
    ON dayu_platform.quant_decision_slots TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.treatment_lines TO dayu_platform_function_owner;

CREATE TRIGGER ineligible_treatment_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_platform.treatment_lines
FOR EACH ROW WHEN (OLD.eligibility_disposition='INELIGIBLE')
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER ineligible_treatment_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.treatment_lines
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.treatment_lines ENABLE ALWAYS TRIGGER ineligible_treatment_no_change_v1;
ALTER TABLE dayu_platform.treatment_lines ENABLE ALWAYS TRIGGER ineligible_treatment_no_truncate_v1;
