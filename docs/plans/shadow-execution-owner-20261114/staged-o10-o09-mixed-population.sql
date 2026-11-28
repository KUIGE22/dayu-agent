-- 以已冻结 C13 的原生终态推进 Q12，再由原 QPOP 冻结同一实验的完整人口。
CREATE TABLE dayu_o10_stage.mixed_population_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,decision_batch_id uuid NOT NULL,
    decision_batch_version bigint NOT NULL,decision_batch_sha256 char(64) NOT NULL,
    initial_units dayu_platform.quant_experiment_units[] NOT NULL,
    population_root_sha256 char(64) NOT NULL,recorded_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256)
    REFERENCES dayu_platform.quant_decision_batches (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256) MATCH FULL,
    CHECK (cardinality(initial_units)>0 AND isfinite(recorded_at) AND population_root_sha256~'^[0-9a-f]{64}$')
);
ALTER TABLE dayu_o10_stage.mixed_population_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o10_stage.mixed_population_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY mixed_population_owner_v1 ON dayu_o10_stage.mixed_population_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
GRANT SELECT,INSERT ON dayu_o10_stage.mixed_population_v1 TO dayu_platform_function_owner;
CREATE TRIGGER mixed_population_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o10_stage.mixed_population_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER mixed_population_no_truncate_v1 BEFORE TRUNCATE ON dayu_o10_stage.mixed_population_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_o10_stage.mixed_population_v1 ENABLE ALWAYS TRIGGER mixed_population_no_change_v1;
ALTER TABLE dayu_o10_stage.mixed_population_v1 ENABLE ALWAYS TRIGGER mixed_population_no_truncate_v1;

CREATE FUNCTION dayu_platform._derive_mixed_o10_unit_v1(
    p_initial dayu_platform.quant_experiment_units,p_batch dayu_platform.quant_decision_batches,
    p_slots dayu_platform.quant_decision_slots[],p_seal dayu_o11_stage.mixed_batch_v1
) RETURNS TABLE(decided dayu_platform.quant_experiment_units,pending dayu_platform.quant_experiment_units)
LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    decision_sources jsonb;
    checkpoint_sources jsonb;
    invalid constant text:='O10_MIXED_UNIT_INVALID';
BEGIN
    IF (p_initial.unit_state,p_initial.row_version,p_initial.last_transition_source_kind)
       IS DISTINCT FROM (p_initial.eligibility_result,1::bigint,'ELIGIBILITY_RESOLUTION')
       OR p_initial.transition_source_manifest_sha256 IS NULL
       OR (p_initial.tenant_id,p_initial.experiment_id,p_initial.experiment_version,p_initial.experiment_config_sha256,
           p_initial.decision_batch_id,p_initial.decision_batch_version,p_initial.decision_batch_sha256)
           IS DISTINCT FROM (p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
                             p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    decided:=p_initial;
    decided.unit_state:='DECIDED';
    decided.row_version:=2;
    IF p_initial.eligibility_result='INELIGIBLE' THEN
        decided.last_transition_source_kind:='INELIGIBLE_DECISION';
        decided.transition_source_manifest_sha256:=dayu_platform._ineligible_unit_transition_hash_v1(
            p_initial,p_batch,'INELIGIBLE',1,p_initial.transition_source_manifest_sha256);
        pending:=decided;
        pending.transition_source_manifest_sha256:=dayu_platform._ineligible_unit_transition_hash_v1(
            decided,p_batch,'DECIDED',2,decided.transition_source_manifest_sha256);
    ELSIF p_initial.eligibility_result='ELIGIBLE' THEN
        -- 槽数组和 Q48 数组的同一序号由 O11 原生终态重放验证。
        SELECT jsonb_agg(jsonb_build_array(s.decision_slot_id,s.slot_sha256,d.event_sha256) ORDER BY s.ordinality),
               jsonb_agg(jsonb_build_array(s.decision_slot_id,(p_seal.checkpoints[s.ordinality]).checkpoint_id,
                    (p_seal.checkpoints[s.ordinality]).checkpoint_sha256,p.last_event_sha256,p.projection_sha256)
                    ORDER BY s.ordinality)
        INTO decision_sources,checkpoint_sources
        FROM unnest(p_slots) WITH ORDINALITY s
        JOIN dayu_platform.quant_decision_disposition_events d
          ON (d.tenant_id,d.decision_slot_id,d.event_ordinal)=(s.tenant_id,s.decision_slot_id,1)
        JOIN dayu_platform.quant_decision_disposition_projections p
          ON (p.tenant_id,p.decision_slot_id,p.disposition)=(s.tenant_id,s.decision_slot_id,'EFFECT_CLOSED')
        WHERE (s.tenant_id,s.unit_id,s.unit_version,s.unit_sha256)
            =(p_initial.tenant_id,p_initial.unit_id,p_initial.unit_version,p_initial.unit_sha256);
        IF jsonb_array_length(decision_sources) IS DISTINCT FROM 3
           OR jsonb_array_length(checkpoint_sources) IS DISTINCT FROM 3 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        decided.last_transition_source_kind:='ELIGIBLE_DECISION';
        decided.transition_source_manifest_sha256:=dayu_platform._outcome_cut_hash_v1(
            'DAYU_STAGED_O10_MIXED_DECISION_V1',
            jsonb_build_array(p_initial,p_seal.slot_root_sha256,p_seal.unit_root_sha256,decision_sources));
        pending:=decided;
        pending.transition_source_manifest_sha256:=dayu_platform._outcome_cut_hash_v1(
            'DAYU_STAGED_O10_MIXED_CHECKPOINT_COMPLETION_V1',
            jsonb_build_array(decided,p_seal.slot_root_sha256,p_seal.unit_root_sha256,checkpoint_sources));
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    pending.unit_state:='OUTCOME_PENDING';
    pending.row_version:=3;
    pending.last_transition_source_kind:='CHECKPOINT_COMPLETION';
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform.freeze_o09_mixed_population_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash char(64)
) RETURNS dayu_platform.quant_experiments
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    batch dayu_platform.quant_decision_batches;
    experiment dayu_platform.quant_experiments;
    expected dayu_platform.quant_experiments;
    written dayu_platform.quant_experiments;
    seal dayu_o11_stage.mixed_batch_v1;
    receipt dayu_o10_stage.mixed_population_v1;
    initials dayu_platform.quant_experiment_units[];
    initial dayu_platform.quant_experiment_units;
    members dayu_platform.quant_experiment_units[];
    member dayu_platform.quant_experiment_units;
    target dayu_platform.quant_experiment_units;
    desired record;
    root char(64);
    replay boolean;
    ordinal integer;
    invalid constant text:='O09_MIXED_POPULATION_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT * INTO STRICT source FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,true);
    experiment:=source.experiment;
    batch:=source.batch;
    members:=source.members;
    IF (batch.input_state,batch.execution_state) IS DISTINCT FROM ('FROZEN','ALL_SLOTS_TERMINAL')
       OR experiment.state NOT IN ('RUNNING','FROZEN')
       OR 1 IS DISTINCT FROM (SELECT count(*) FROM dayu_platform.quant_decision_batches b
           WHERE (b.tenant_id,b.experiment_id,b.experiment_version)=(p_tenant,p_experiment,p_experiment_version))
       OR cardinality(members)::bigint IS DISTINCT FROM (SELECT count(*) FROM dayu_platform.quant_experiment_units u
           WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Q13 必须已有不可变回执。O11 此次只重放并重算六槽及 O49 来源。
    SELECT s.* INTO STRICT seal FROM dayu_o11_stage.mixed_batch_v1 s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash);
    PERFORM p.decision_slot_id FROM dayu_platform.stage_o11_mixed_batch_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) p;

    SELECT r.* INTO receipt FROM dayu_o10_stage.mixed_population_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version)=(p_tenant,p_experiment,p_experiment_version);
    replay:=FOUND;
    IF replay THEN
        IF (receipt.experiment_config_sha256,receipt.decision_batch_id,
            receipt.decision_batch_version,receipt.decision_batch_sha256,receipt.recorded_at)
           IS DISTINCT FROM (p_experiment_hash,p_batch,p_batch_version,p_batch_hash,experiment.sealed_at)
           OR experiment.state<>'FROZEN' OR cardinality(receipt.initial_units)<>cardinality(members) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        initials:=receipt.initial_units;
    ELSE
        IF experiment.state<>'RUNNING' OR experiment.sealed_at IS NOT NULL
           OR experiment.frozen_materialized_unit_count IS NOT NULL
           OR experiment.frozen_materialized_unit_manifest_root_sha256 IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        initials:=members;
    END IF;
    FOR ordinal IN 1..cardinality(initials) LOOP
        initial:=initials[ordinal];
        member:=members[ordinal];
        SELECT * INTO STRICT desired FROM dayu_platform._derive_mixed_o10_unit_v1(initial,batch,source.slots,seal);
        IF NOT replay THEN
            IF initial.eligibility_result='INELIGIBLE' THEN
                -- 原 O10 两次 CAS 负责不合格单元。每次都核对完整原生后像。
                member:=dayu_platform.advance_quant_experiment_unit_v1(
                    p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
                    initial.unit_id,initial.unit_version,initial.unit_sha256,
                    initial.unit_state,initial.row_version,initial.transition_source_manifest_sha256);
                IF member IS DISTINCT FROM desired.decided THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
                member:=dayu_platform.advance_quant_experiment_unit_v1(
                    p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
                    member.unit_id,member.unit_version,member.unit_sha256,
                    member.unit_state,member.row_version,member.transition_source_manifest_sha256);
            ELSE
                FOREACH target IN ARRAY ARRAY[desired.decided::dayu_platform.quant_experiment_units,
                                              desired.pending::dayu_platform.quant_experiment_units] LOOP
                    UPDATE dayu_platform.quant_experiment_units u
                    SET unit_state=target.unit_state,row_version=target.row_version,
                        last_transition_source_kind=target.last_transition_source_kind,
                        transition_source_manifest_sha256=target.transition_source_manifest_sha256
                    WHERE (u.tenant_id,u.unit_id,u.unit_version)=(initial.tenant_id,initial.unit_id,initial.unit_version)
                      AND u IS NOT DISTINCT FROM member
                    RETURNING u.* INTO STRICT member;
                    IF member IS DISTINCT FROM target THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
                END LOOP;
            END IF;
        END IF;
        IF member IS DISTINCT FROM desired.pending THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END LOOP;

    root:=dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant,p_experiment,p_experiment_version);
    IF (root~'^[0-9a-f]{64}$') IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF replay THEN
        IF (experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256)
           IS DISTINCT FROM (cardinality(initials),root) OR receipt.population_root_sha256 IS DISTINCT FROM root THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN experiment;
    END IF;
    expected:=experiment;
    expected.state:='FROZEN';
    expected.row_version:=experiment.row_version+1;
    expected.sealed_at:=clock_timestamp();
    expected.frozen_materialized_unit_count:=cardinality(initials);
    expected.frozen_materialized_unit_manifest_root_sha256:=root;
    UPDATE dayu_platform.quant_experiments e
    SET state=expected.state,row_version=expected.row_version,sealed_at=expected.sealed_at,
        frozen_materialized_unit_count=expected.frozen_materialized_unit_count,
        frozen_materialized_unit_manifest_root_sha256=expected.frozen_materialized_unit_manifest_root_sha256
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
          =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e IS NOT DISTINCT FROM experiment
    RETURNING e.* INTO STRICT written;
    IF written IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_o10_stage.mixed_population_v1 VALUES
        (p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
         initials,root,expected.sealed_at);
    RETURN written;
EXCEPTION
    WHEN lock_not_available THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O09_MIXED_POPULATION_LOCKED';
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._derive_mixed_o10_unit_v1(dayu_platform.quant_experiment_units,
    dayu_platform.quant_decision_batches,dayu_platform.quant_decision_slots[],dayu_o11_stage.mixed_batch_v1)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.freeze_o09_mixed_population_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_mixed_o10_unit_v1(dayu_platform.quant_experiment_units,
    dayu_platform.quant_decision_batches,dayu_platform.quant_decision_slots[],dayu_o11_stage.mixed_batch_v1),
    dayu_platform.freeze_o09_mixed_population_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.freeze_o09_mixed_population_v1(uuid,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;
