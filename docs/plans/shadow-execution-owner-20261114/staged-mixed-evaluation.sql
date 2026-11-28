-- 原生 O33 封存后，以同一次 CAS 事务完成已冻结混合群体的 Q12/Q10。
CREATE TABLE dayu_outcome_held.mixed_evaluation_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,outcome_snapshot_version bigint NOT NULL,outcome_snapshot_sha256 char(64) NOT NULL,
    frozen_experiment dayu_platform.quant_experiments NOT NULL,
    sealed_boundary dayu_platform.common_outcome_snapshots NOT NULL,
    transition_root_sha256 char(64) NOT NULL,evaluated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    REFERENCES dayu_platform.common_outcome_snapshots (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256) MATCH FULL,
    CHECK (transition_root_sha256 COLLATE "C"~'^[0-9a-f]{64}$' AND isfinite(evaluated_at))
);
ALTER TABLE dayu_outcome_held.mixed_evaluation_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_outcome_held.mixed_evaluation_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY mixed_evaluation_owner_v1 ON dayu_outcome_held.mixed_evaluation_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_outcome_held.mixed_evaluation_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_outcome_held.mixed_evaluation_v1 TO dayu_platform_function_owner;
CREATE TRIGGER mixed_evaluation_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_outcome_held.mixed_evaluation_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER mixed_evaluation_no_truncate_v1 BEFORE TRUNCATE ON dayu_outcome_held.mixed_evaluation_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_outcome_held.mixed_evaluation_v1 ENABLE ALWAYS TRIGGER mixed_evaluation_no_change_v1;
ALTER TABLE dayu_outcome_held.mixed_evaluation_v1 ENABLE ALWAYS TRIGGER mixed_evaluation_no_truncate_v1;

CREATE FUNCTION dayu_platform.stage_mixed_evaluation_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64)
) RETURNS dayu_platform.quant_experiments
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments;
    expected_experiment dayu_platform.quant_experiments;
    common dayu_platform.common_outcome_snapshots;
    checked_common dayu_platform.common_outcome_snapshots;
    frozen dayu_o10_stage.mixed_population_v1;
    seal dayu_o11_stage.mixed_batch_v1;
    batch dayu_platform.quant_decision_batches;
    retained dayu_outcome_held.mixed_evaluation_v1;
    expected_receipt dayu_outcome_held.mixed_evaluation_v1;
    source record;
    desired record;
    live_units dayu_platform.quant_experiment_units[];
    unit_before dayu_platform.quant_experiment_units;
    unit_after dayu_platform.quant_experiment_units;
    written dayu_platform.quant_experiment_units;
    ordinal integer;
    count_outcomes bigint;
    canonical_rows jsonb;
    hashes_valid boolean;
    arm_outcomes jsonb;
    transitions jsonb:='[]'::jsonb;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    first_capture boolean;
    invalid constant text:='MIXED_EVALUATION_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='MIXED_EVALUATION_REQUIRES_REPEATABLE_READ';
    END IF;

    -- 原 O33 策略锁在前，随后采用原 C13 的 Q10 → Q13 → Q12 锁序。
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p JOIN dayu_platform.quant_experiments e
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND p.state='SEALED'
    FOR SHARE OF p NOWAIT;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE NOWAIT;
    SELECT r.* INTO STRICT frozen FROM dayu_o10_stage.mixed_population_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version)
        =(p_tenant,p_experiment,p_experiment_version) FOR UPDATE NOWAIT;
    IF (batch.experiment_config_sha256,batch.decision_batch_id,batch.decision_batch_version,batch.decision_batch_sha256,
        batch.input_state,batch.execution_state)
        IS DISTINCT FROM (p_experiment_hash,frozen.decision_batch_id,frozen.decision_batch_version,
            frozen.decision_batch_sha256,'FROZEN','ALL_SLOTS_TERMINAL') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM u.unit_id FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
    ORDER BY u.unit_ordinal,u.unit_id FOR UPDATE NOWAIT;
    SELECT * INTO STRICT source FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
        frozen.decision_batch_id,frozen.decision_batch_version,frozen.decision_batch_sha256,true);
    live_units:=source.members;
    SELECT s.* INTO STRICT seal FROM dayu_o11_stage.mixed_batch_v1 s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          frozen.decision_batch_id,frozen.decision_batch_version,frozen.decision_batch_sha256);
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE NOWAIT;
    IF ((common.snapshot_state,common.row_version,common.cost_set_state)=('SEALED',2,'SEALED')
        AND isfinite(common.sealed_at) AND common.sealed_at>=common.cut_sealed_at
        AND isfinite(experiment.sealed_at) AND experiment.sealed_at=frozen.recorded_at
        AND experiment.sealed_at<=common.cost_cutoff_at
        AND common.materialized_unit_count=cardinality(live_units)
        AND common.materialized_unit_count=cardinality(frozen.initial_units)
        AND common.materialized_unit_count=(SELECT count(*) FROM dayu_platform.quant_experiment_units u
            WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version))
        AND common.expected_unit_outcome_count=3::bigint*common.materialized_unit_count
        AND common.materialized_unit_manifest_root_sha256=frozen.population_root_sha256
        AND common.materialized_unit_manifest_root_sha256=dayu_platform.experiment_frozen_unit_population_root_v1(
            p_tenant,p_experiment,p_experiment_version)
        AND (common.materialized_unit_count,common.materialized_unit_manifest_root_sha256)
            =(experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO retained FROM dayu_outcome_held.mixed_evaluation_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version)=(p_tenant,p_experiment,p_experiment_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF experiment.state<>'FROZEN' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        -- 先按原 O33 重验已封存的整套结果、Q85、Q70/Q88 和人口，再开始任何生命周期写入。
        checked_common:=dayu_platform.finalize_common_outcome_snapshot_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
        IF checked_common IS DISTINCT FROM common THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        expected_receipt.frozen_experiment:=experiment;
        expected_receipt.evaluated_at:=clock_timestamp();
    ELSE
        IF retained.sealed_boundary IS DISTINCT FROM common THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='MIXED_EVALUATION_SOURCE_CONFLICT';
        END IF;
        expected_receipt.frozen_experiment:=retained.frozen_experiment;
        expected_receipt.evaluated_at:=retained.evaluated_at;
    END IF;
    IF (isfinite(expected_receipt.evaluated_at) AND expected_receipt.evaluated_at>=common.sealed_at
        AND (expected_receipt.frozen_experiment).state='FROZEN'
        AND (expected_receipt.frozen_experiment).row_version BETWEEN 1 AND 9223372036854775806) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Q53 的原 Q56 根独立约束全量字节，Q12 物理状态变化不参与结果根。
    SELECT count(*),jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
        ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text)),
        bool_and(o.outcome_sha256 IS NOT DISTINCT FROM CASE o.eligibility_result
            WHEN 'INELIGIBLE' THEN dayu_platform._unit_ineligible_outcome_hash_v1(o)
            WHEN 'ELIGIBLE' THEN dayu_platform._unit_realized_outcome_hash_v1(o) END)
    INTO count_outcomes,canonical_rows,hashes_valid
    FROM dayu_platform.unit_outcomes o
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256)
        =(p_tenant,p_snapshot,p_snapshot_version,p_snapshot_hash);
    IF count_outcomes IS DISTINCT FROM common.expected_unit_outcome_count OR hashes_valid IS DISTINCT FROM true
       OR common.unit_outcome_manifest_root_sha256 IS DISTINCT FROM
          dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_UNIT_OUTCOMES_V1',canonical_rows) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR ordinal IN 1..cardinality(live_units) LOOP
        SELECT d.pending INTO STRICT desired FROM dayu_platform._derive_mixed_o10_unit_v1(
            frozen.initial_units[ordinal],batch,source.slots,seal) d;
        unit_before:=desired.pending;
        SELECT jsonb_agg(jsonb_build_array(o.arm_id,o.arm_code,o.outcome_sha256)
            ORDER BY array_position(arms,o.arm_code::text))
        INTO arm_outcomes FROM dayu_platform.unit_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,
               o.unit_id,o.unit_version,o.unit_sha256)
            =(p_tenant,p_snapshot,p_snapshot_version,p_snapshot_hash,
              unit_before.unit_id,unit_before.unit_version,unit_before.unit_sha256);
        IF jsonb_array_length(arm_outcomes) IS DISTINCT FROM 3 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        unit_after:=unit_before;
        unit_after.unit_state:='EVALUATED';
        unit_after.row_version:=unit_before.row_version+1;
        unit_after.last_transition_source_kind:='OUTCOME_COMPLETION';
        unit_after.evaluated_at:=expected_receipt.evaluated_at;
        unit_after.transition_source_manifest_sha256:=dayu_platform._outcome_cut_hash_v1(
            'DAYU_STAGED_MIXED_EVALUATED_UNIT_V1',jsonb_build_array(
                unit_before.unit_id,unit_before.unit_version,unit_before.unit_sha256,unit_before.transition_source_manifest_sha256,
                p_snapshot,p_snapshot_version,p_snapshot_hash,common.unit_outcome_manifest_root_sha256,
                arm_outcomes,unit_after.row_version,unit_after.evaluated_at));
        IF first_capture THEN
            UPDATE dayu_platform.quant_experiment_units u
            SET unit_state=unit_after.unit_state,row_version=unit_after.row_version,
                last_transition_source_kind=unit_after.last_transition_source_kind,
                transition_source_manifest_sha256=unit_after.transition_source_manifest_sha256,evaluated_at=unit_after.evaluated_at
            WHERE (u.tenant_id,u.unit_id,u.unit_version)=(p_tenant,unit_before.unit_id,unit_before.unit_version)
              AND u IS NOT DISTINCT FROM unit_before RETURNING u.* INTO STRICT written;
        ELSE
            written:=live_units[ordinal];
        END IF;
        IF written IS DISTINCT FROM unit_after THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        transitions:=transitions||jsonb_build_array(jsonb_build_array(
            written.unit_id,written.unit_version,written.unit_sha256,written.transition_source_manifest_sha256));
    END LOOP;

    expected_receipt.tenant_id:=p_tenant;
    expected_receipt.experiment_id:=p_experiment;
    expected_receipt.experiment_version:=p_experiment_version;
    expected_receipt.experiment_config_sha256:=p_experiment_hash;
    expected_receipt.outcome_snapshot_id:=p_snapshot;
    expected_receipt.outcome_snapshot_version:=p_snapshot_version;
    expected_receipt.outcome_snapshot_sha256:=p_snapshot_hash;
    expected_receipt.sealed_boundary:=common;
    expected_receipt.transition_root_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_MIXED_EVALUATION_V1',transitions);
    expected_experiment:=expected_receipt.frozen_experiment;
    expected_experiment.state:='EVALUATED';
    expected_experiment.row_version:=expected_experiment.row_version+1;
    IF first_capture THEN
        UPDATE dayu_platform.quant_experiments e SET state=expected_experiment.state,row_version=expected_experiment.row_version
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash)
          AND e IS NOT DISTINCT FROM experiment RETURNING e.* INTO STRICT experiment;
        INSERT INTO dayu_outcome_held.mixed_evaluation_v1 SELECT (expected_receipt).* RETURNING * INTO STRICT retained;
    END IF;
    IF experiment IS DISTINCT FROM expected_experiment OR retained IS DISTINCT FROM expected_receipt THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN experiment;
EXCEPTION
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN lock_not_available OR serialization_failure THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='MIXED_EVALUATION_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.stage_mixed_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.stage_mixed_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_mixed_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (evaluated_at) ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
