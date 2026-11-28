-- 合格 BUY/VETO 单元的 O10 候选。只以 O11 保留的三槽和终态证据推进原 Q12。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR pg_catalog.to_regclass('dayu_o11_stage.buy_veto_batch_v1') IS NULL
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_trigger t
           WHERE t.tgrelid='dayu_platform.quant_experiment_units'::pg_catalog.regclass
             AND t.tgfoid=pg_catalog.to_regprocedure('dayu_platform.guard_q012_storage_v1()')
             AND t.tgname='tr_q012_storage_v1' AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O10_BUY_VETO_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE SCHEMA dayu_o10_stage;
REVOKE ALL ON SCHEMA dayu_o10_stage FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_o10_stage TO dayu_platform_function_owner;
CREATE TABLE dayu_o10_stage.buy_veto_unit_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,decision_batch_id uuid NOT NULL,
    decision_batch_version bigint NOT NULL,decision_batch_sha256 character(64) NOT NULL,
    initial_unit dayu_platform.quant_experiment_units NOT NULL,
    decision_manifest_sha256 character(64) NOT NULL,
    checkpoint_manifest_sha256 character(64) NOT NULL,
    recorded_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,decision_batch_id,decision_batch_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
      decision_batch_id,decision_batch_version,decision_batch_sha256)
    REFERENCES dayu_platform.quant_decision_batches (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
      decision_batch_id,decision_batch_version,decision_batch_sha256) MATCH FULL,
    CHECK (decision_manifest_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND checkpoint_manifest_sha256 COLLATE "C"~'^[0-9a-f]{64}$' AND isfinite(recorded_at))
);
ALTER TABLE dayu_o10_stage.buy_veto_unit_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o10_stage.buy_veto_unit_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY buy_veto_unit_owner_v1 ON dayu_o10_stage.buy_veto_unit_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
GRANT SELECT,INSERT ON dayu_o10_stage.buy_veto_unit_v1 TO dayu_platform_function_owner;
CREATE TRIGGER buy_veto_unit_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o10_stage.buy_veto_unit_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER buy_veto_unit_no_truncate_v1 BEFORE TRUNCATE ON dayu_o10_stage.buy_veto_unit_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_o10_stage.buy_veto_unit_v1 ENABLE ALWAYS TRIGGER buy_veto_unit_no_change_v1;
ALTER TABLE dayu_o10_stage.buy_veto_unit_v1 ENABLE ALWAYS TRIGGER buy_veto_unit_no_truncate_v1;

CREATE FUNCTION dayu_platform._derive_o10_buy_veto_manifests_v1(
    p_initial dayu_platform.quant_experiment_units,p_batch dayu_platform.quant_decision_batches
) RETURNS TABLE(decision_manifest_sha256 character(64),checkpoint_manifest_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    seal dayu_o11_stage.buy_veto_batch_v1%ROWTYPE;
    slots dayu_platform.quant_decision_slots[];
    slot dayu_platform.quant_decision_slots%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    projection dayu_platform.quant_decision_disposition_projections%ROWTYPE;
    decision_event dayu_platform.quant_decision_disposition_events%ROWTYPE;
    scope jsonb;
    batch_meta jsonb;
    eligibility jsonb;
    decision_sources jsonb:='[]'::jsonb;
    checkpoint_sources jsonb:='[]'::jsonb;
    slot_root character(64);
    unit_root character(64);
    ordinal integer;
    invalid constant text:='O10_BUY_VETO_UNIT_INVALID';
BEGIN
    IF (p_initial.tenant_id,p_initial.experiment_id,p_initial.experiment_version,p_initial.experiment_config_sha256,
        p_initial.decision_batch_id,p_initial.decision_batch_version,p_initial.decision_batch_sha256)
       IS DISTINCT FROM (p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
        p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256)
       OR (p_initial.unit_state,p_initial.row_version,p_initial.last_transition_source_kind,p_initial.eligibility_result,
           p_initial.ineligible_reason,p_initial.evaluated_at,p_initial.unit_ordinal)
          IS DISTINCT FROM ('ELIGIBLE',1::bigint,'ELIGIBILITY_RESOLUTION','ELIGIBLE',NULL,NULL,0)
       OR (p_batch.input_state,p_batch.input_row_version,p_batch.execution_state,p_batch.execution_row_version,
           p_batch.expected_unit_count,p_batch.eligible_unit_count,p_batch.ineligible_unit_count,p_batch.expected_slot_count,
           p_batch.execution_failure_code)
          IS DISTINCT FROM ('FROZEN',2::bigint,'ALL_SLOTS_TERMINAL',1::bigint,1,1,0,3,NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO STRICT seal FROM dayu_o11_stage.buy_veto_batch_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.decision_batch_id,r.decision_batch_version,r.decision_batch_sha256)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
          p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256);
    IF (seal.unit_root_sha256,seal.slot_root_sha256,seal.recorded_at,seal.recorded_at,cardinality(seal.checkpoints))
       IS DISTINCT FROM (p_batch.unit_manifest_root_sha256,p_batch.slot_manifest_root_sha256,
                         p_batch.sealed_at,p_batch.execution_closed_at,3) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(s ORDER BY array_position(ARRAY['Q0','A1','A2'],s.arm_code::text)) INTO slots
    FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(p_initial.tenant_id,p_initial.experiment_id,p_initial.experiment_version,p_initial.experiment_config_sha256,
          p_initial.decision_batch_id,p_initial.decision_batch_version,p_initial.decision_batch_sha256);
    IF ARRAY(SELECT s.arm_code::text FROM unnest(slots) s) IS DISTINCT FROM ARRAY['Q0','A1','A2']
       OR EXISTS (SELECT 1 FROM unnest(slots) s WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id)
          IS DISTINCT FROM (p_initial.unit_id,p_initial.unit_version,p_initial.unit_sha256,
                            p_initial.candidate_id,p_initial.security_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    unit_root:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_UNIT_MANIFEST_V1',
        jsonb_build_array(jsonb_build_array(p_initial.unit_ordinal,p_initial.unit_sha256)));
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_SLOT_MANIFEST_V1',
        jsonb_agg(jsonb_build_array(s.arm_code,s.slot_sha256) ORDER BY s.ordinality))
    INTO slot_root FROM unnest(slots) WITH ORDINALITY s;
    IF (unit_root,slot_root) IS DISTINCT FROM (seal.unit_root_sha256,seal.slot_root_sha256)
       OR (SELECT count(*) FROM dayu_platform.quant_decision_disposition_events e
           WHERE (e.tenant_id,e.decision_batch_id,e.decision_batch_version)
               =(p_batch.tenant_id,p_batch.decision_batch_id,p_batch.decision_batch_version))<>9
       OR (SELECT count(*) FROM dayu_platform.quant_decision_disposition_projections p
           WHERE (p.tenant_id,p.decision_batch_id,p.decision_batch_version)
               =(p_batch.tenant_id,p_batch.decision_batch_id,p_batch.decision_batch_version))<>3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR ordinal IN 1..3 LOOP
        slot:=slots[ordinal];
        checkpoint:=seal.checkpoints[ordinal];
        -- 只重验 O11 已有行和原 Q48 后像，禁止读取活跃投影作为历史替代。
        projection:=dayu_platform._stage_o11_buy_veto_slot_v1(slot,checkpoint,seal.recorded_at,false);
        SELECT e.* INTO STRICT decision_event FROM dayu_platform.quant_decision_disposition_events e
        WHERE (e.tenant_id,e.decision_slot_id,e.event_ordinal)=(slot.tenant_id,slot.decision_slot_id,1);
        decision_sources:=decision_sources||jsonb_build_array(jsonb_build_array(
            slot.arm_code,slot.arm_id,slot.decision_slot_id,slot.execution_window_id,slot.slot_sha256,decision_event.event_sha256));
        checkpoint_sources:=checkpoint_sources||jsonb_build_array(jsonb_build_array(
            slot.arm_code,checkpoint.checkpoint_id,checkpoint.checkpoint_version,checkpoint.checkpoint_sha256,
            checkpoint.state,checkpoint.row_version,projection.last_event_sha256,projection.projection_sha256));
    END LOOP;

    scope:=jsonb_build_array(p_initial.tenant_id,p_initial.experiment_id,p_initial.experiment_version,
        p_initial.experiment_config_sha256,p_initial.decision_batch_id,p_initial.decision_batch_version,
        p_initial.decision_batch_sha256,p_initial.unit_id,p_initial.unit_version,p_initial.unit_sha256,
        p_initial.candidate_id,p_initial.security_id,p_initial.unit_ordinal);
    batch_meta:=jsonb_build_array(p_batch.unit_manifest_root_sha256,p_batch.slot_manifest_root_sha256,
        p_batch.expected_unit_count,p_batch.eligible_unit_count,p_batch.ineligible_unit_count,p_batch.expected_slot_count);
    eligibility:=jsonb_build_array(p_initial.eligibility_result,p_initial.ineligible_reason,p_initial.eligibility_policy_version,
        p_initial.eligibility_policy_sha256,p_initial.eligibility_input_sha256,p_initial.eligibility_receipt_id,
        p_initial.eligibility_receipt_version,p_initial.eligibility_receipt_sha256);
    decision_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O10_BUY_VETO_TRANSITION_V1',
        jsonb_build_array(scope,jsonb_build_array('ELIGIBLE',1,p_initial.transition_source_manifest_sha256,
            'DECIDED',2,'ELIGIBLE_DECISION'),batch_meta,eligibility,decision_sources));
    checkpoint_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O10_BUY_VETO_TRANSITION_V1',
        jsonb_build_array(scope,jsonb_build_array('DECIDED',2,decision_manifest_sha256,
            'OUTCOME_PENDING',3,'CHECKPOINT_COMPLETION'),batch_meta,eligibility,checkpoint_sources));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._read_o10_buy_veto_unit_v1(p_unit dayu_platform.quant_experiment_units)
RETURNS dayu_platform.quant_experiment_units
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    receipt dayu_o10_stage.buy_veto_unit_v1%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    expected dayu_platform.quant_experiment_units%ROWTYPE;
    manifests record;
    invalid constant text:='O10_BUY_VETO_UNIT_INVALID';
BEGIN
    SELECT r.* INTO STRICT receipt FROM dayu_o10_stage.buy_veto_unit_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.decision_batch_id,r.decision_batch_version,r.decision_batch_sha256)
        =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
          p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
          p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256);
    SELECT m.* INTO STRICT manifests
    FROM dayu_platform._derive_o10_buy_veto_manifests_v1(receipt.initial_unit,batch) m;
    IF (receipt.decision_manifest_sha256,receipt.checkpoint_manifest_sha256)
       IS DISTINCT FROM (manifests.decision_manifest_sha256,manifests.checkpoint_manifest_sha256)
       OR (receipt.recorded_at>=batch.sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=receipt.initial_unit;
    expected.unit_state:='OUTCOME_PENDING';
    expected.row_version:=3;
    expected.last_transition_source_kind:='CHECKPOINT_COMPLETION';
    expected.transition_source_manifest_sha256:=manifests.checkpoint_manifest_sha256;
    IF p_unit IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN expected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.stage_o10_buy_veto_unit_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64)
) RETURNS dayu_platform.quant_experiment_units
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    member dayu_platform.quant_experiment_units%ROWTYPE;
    initial dayu_platform.quant_experiment_units%ROWTYPE;
    expected dayu_platform.quant_experiment_units%ROWTYPE;
    receipt dayu_o10_stage.buy_veto_unit_v1%ROWTYPE;
    manifests record;
    invalid constant text:='O10_BUY_VETO_UNIT_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O10_BUY_VETO_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;
    SELECT u.* INTO STRICT member FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;

    IF (experiment.state IN ('RUNNING','FROZEN') AND
        (member.horizon_id,member.policy_snapshot_id,member.policy_snapshot_version,member.policy_snapshot_sha256)
        =(experiment.horizon_id,experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256))
       IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF member.unit_state='OUTCOME_PENDING' THEN
        RETURN dayu_platform._read_o10_buy_veto_unit_v1(member);
    END IF;
    IF experiment.state<>'RUNNING' OR member.unit_state<>'ELIGIBLE' OR EXISTS (
        SELECT 1 FROM dayu_o10_stage.buy_veto_unit_v1 r
        WHERE (r.tenant_id,r.decision_batch_id,r.decision_batch_version)=(p_tenant,p_batch,p_batch_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    initial:=member;
    SELECT m.* INTO STRICT manifests FROM dayu_platform._derive_o10_buy_veto_manifests_v1(initial,batch) m;
    receipt:=ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
        initial,manifests.decision_manifest_sha256,manifests.checkpoint_manifest_sha256,
        clock_timestamp())::dayu_o10_stage.buy_veto_unit_v1;
    IF (receipt.recorded_at>=batch.sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=initial;
    expected.unit_state:='DECIDED';
    expected.row_version:=2;
    expected.last_transition_source_kind:='ELIGIBLE_DECISION';
    expected.transition_source_manifest_sha256:=manifests.decision_manifest_sha256;
    UPDATE dayu_platform.quant_experiment_units u
    SET unit_state=expected.unit_state,row_version=expected.row_version,
        last_transition_source_kind=expected.last_transition_source_kind,
        transition_source_manifest_sha256=expected.transition_source_manifest_sha256
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,initial.unit_id,initial.unit_version,initial.unit_sha256) AND u IS NOT DISTINCT FROM initial
    RETURNING u.* INTO STRICT member;
    IF member IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    expected.unit_state:='OUTCOME_PENDING';
    expected.row_version:=3;
    expected.last_transition_source_kind:='CHECKPOINT_COMPLETION';
    expected.transition_source_manifest_sha256:=manifests.checkpoint_manifest_sha256;
    UPDATE dayu_platform.quant_experiment_units u
    SET unit_state=expected.unit_state,row_version=expected.row_version,
        last_transition_source_kind=expected.last_transition_source_kind,
        transition_source_manifest_sha256=expected.transition_source_manifest_sha256
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,initial.unit_id,initial.unit_version,initial.unit_sha256) AND u IS NOT DISTINCT FROM member
    RETURNING u.* INTO STRICT member;
    IF member IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_o10_stage.buy_veto_unit_v1 SELECT (receipt).*;
    RETURN member;
EXCEPTION
    WHEN no_data_found OR too_many_rows OR unique_violation THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN serialization_failure OR lock_not_available THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O10_BUY_VETO_UNIT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._derive_o10_buy_veto_manifests_v1(dayu_platform.quant_experiment_units,
    dayu_platform.quant_decision_batches) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_o10_buy_veto_unit_v1(dayu_platform.quant_experiment_units) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_o10_buy_veto_unit_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_o10_buy_veto_manifests_v1(dayu_platform.quant_experiment_units,
    dayu_platform.quant_decision_batches),dayu_platform._read_o10_buy_veto_unit_v1(dayu_platform.quant_experiment_units),
    dayu_platform.stage_o10_buy_veto_unit_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_o10_buy_veto_unit_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (unit_state,row_version,last_transition_source_kind,transition_source_manifest_sha256)
    ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
