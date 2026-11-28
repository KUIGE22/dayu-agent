-- 隔离的 O11 已有终态来源封存。此 profile 采用已采纳的 S1-R11/R13 最终关闭时钟。
-- C9 的首次决策时钟只获其独立 authoring 授权；若原 q062-storage 已激活，拒绝共装。
-- 新摘要域为本 staged profile。公开入口只接收 Q13 精确定位，不授予通用 O02 权限。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR pg_catalog.to_regprocedure('dayu_platform.guard_q013_storage_v1()') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.guard_q062_storage_v1()') IS NOT NULL
       OR pg_catalog.to_regprocedure(
         'dayu_shadow_execution._read_o11_buy_veto_checkpoint_v1(dayu_platform.quant_experiment_units,dayu_platform.quant_decision_slots)')
            IS NULL
       OR EXISTS (SELECT 1 FROM dayu_platform.quant_decision_disposition_events)
       OR EXISTS (SELECT 1 FROM dayu_platform.quant_decision_disposition_projections) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O11_BUY_VETO_INSTALL_CONFLICT';
    END IF;
END;
$install$;

ALTER TABLE dayu_platform.quant_decision_disposition_projections
    ADD CONSTRAINT staged_o11_final_slot_time_v1 CHECK (
      (disposition IN ('EFFECT_CLOSED','FAILED_CLOSED'))=(closed_at IS NOT NULL) AND row_version=last_event_ordinal
      AND (closed_at IS NULL OR isfinite(closed_at)));
ALTER TABLE dayu_platform.quant_decision_disposition_events
    ADD CONSTRAINT staged_o11_event_edge_v1 CHECK (
      isfinite(occurred_at) AND CASE WHEN event_ordinal=0 THEN (from_disposition,to_disposition)=('PENDING','PENDING')
      ELSE (from_disposition='PENDING' AND to_disposition IN ('NO_TRADE','FALLBACK','CANCELLED','TREATMENT_TERMINAL','FAILED_CLOSED'))
        OR (from_disposition IN ('NO_TRADE','FALLBACK','CANCELLED','TREATMENT_TERMINAL')
            AND to_disposition IN ('EFFECT_CLOSED','FAILED_CLOSED')) END);
CREATE TRIGGER staged_o11_event_no_change_v1 BEFORE UPDATE OR DELETE
    ON dayu_platform.quant_decision_disposition_events FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_o11_event_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.quant_decision_disposition_events FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.quant_decision_disposition_events ENABLE ALWAYS TRIGGER staged_o11_event_no_change_v1;
ALTER TABLE dayu_platform.quant_decision_disposition_events ENABLE ALWAYS TRIGGER staged_o11_event_no_truncate_v1;

-- Q62 在同一事务逐次追随一条原 Q61，最终态不可重开或重新定时。
CREATE FUNCTION dayu_platform._guard_staged_o11_projection_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    matching_event dayu_platform.quant_decision_disposition_events%ROWTYPE;
    invalid constant text:='O11_BUY_VETO_PROJECTION_EVENT_MISMATCH';
BEGIN
    IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.disposition IN ('EFFECT_CLOSED','FAILED_CLOSED')) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O11_BUY_VETO_PROJECTION_IMMUTABLE';
    END IF;
    IF TG_OP='INSERT' THEN
        IF (NEW.row_version,NEW.last_event_ordinal,NEW.disposition) IS DISTINCT FROM (0::bigint,0,'PENDING') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        IF NEW.row_version::numeric IS DISTINCT FROM OLD.row_version::numeric+1
           OR (to_jsonb(NEW)-ARRAY['last_event_ordinal','last_event_sha256','disposition','fallback_code',
                'closed_reason','row_version','closed_at','projection_sha256'])
              IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['last_event_ordinal','last_event_sha256','disposition','fallback_code',
                'closed_reason','row_version','closed_at','projection_sha256']) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    SELECT e.* INTO STRICT matching_event FROM dayu_platform.quant_decision_disposition_events e
    WHERE (e.tenant_id,e.decision_slot_id,e.event_ordinal,e.event_sha256)
        =(NEW.tenant_id,NEW.decision_slot_id,NEW.last_event_ordinal,NEW.last_event_sha256);
    IF (matching_event.to_disposition,matching_event.fallback_code,matching_event.closed_reason,
        CASE WHEN matching_event.to_disposition IN ('EFFECT_CLOSED','FAILED_CLOSED') THEN matching_event.occurred_at END)
       IS DISTINCT FROM (NEW.disposition,NEW.fallback_code,NEW.closed_reason,NEW.closed_at)
       OR (TG_OP='UPDATE' AND matching_event.from_disposition IS DISTINCT FROM OLD.disposition)
       OR NEW.projection_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_DISPOSITION_PROJECTION_V1',
            to_jsonb(NEW)-'projection_sha256') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._guard_staged_o11_projection_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._guard_staged_o11_projection_v1()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER staged_o11_projection_guard_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.quant_decision_disposition_projections
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_staged_o11_projection_v1();
CREATE TRIGGER staged_o11_projection_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.quant_decision_disposition_projections
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.quant_decision_disposition_projections ENABLE ALWAYS TRIGGER staged_o11_projection_guard_v1;
ALTER TABLE dayu_platform.quant_decision_disposition_projections ENABLE ALWAYS TRIGGER staged_o11_projection_no_truncate_v1;

CREATE SCHEMA dayu_o11_stage;
REVOKE ALL ON SCHEMA dayu_o11_stage FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_o11_stage TO dayu_platform_function_owner;
CREATE TABLE dayu_o11_stage.buy_veto_batch_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,decision_batch_id uuid NOT NULL,
    decision_batch_version bigint NOT NULL,decision_batch_sha256 character(64) NOT NULL,
    slot_root_sha256 character(64) NOT NULL,unit_root_sha256 character(64) NOT NULL,
    checkpoints dayu_platform.unit_arm_continuation_checkpoints[] NOT NULL,
    recorded_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,decision_batch_id,decision_batch_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
      decision_batch_id,decision_batch_version,decision_batch_sha256)
    REFERENCES dayu_platform.quant_decision_batches (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
      decision_batch_id,decision_batch_version,decision_batch_sha256) MATCH FULL,
    CHECK (cardinality(checkpoints)=3 AND isfinite(recorded_at))
);
ALTER TABLE dayu_o11_stage.buy_veto_batch_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o11_stage.buy_veto_batch_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY buy_veto_batch_owner_v1 ON dayu_o11_stage.buy_veto_batch_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
GRANT SELECT,INSERT ON dayu_o11_stage.buy_veto_batch_v1 TO dayu_platform_function_owner;
CREATE TRIGGER buy_veto_batch_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o11_stage.buy_veto_batch_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER buy_veto_batch_no_truncate_v1 BEFORE TRUNCATE ON dayu_o11_stage.buy_veto_batch_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_o11_stage.buy_veto_batch_v1 ENABLE ALWAYS TRIGGER buy_veto_batch_no_change_v1;
ALTER TABLE dayu_o11_stage.buy_veto_batch_v1 ENABLE ALWAYS TRIGGER buy_veto_batch_no_truncate_v1;

CREATE FUNCTION dayu_platform._stage_o11_buy_veto_slot_v1(
    p_slot dayu_platform.quant_decision_slots,p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_stamp timestamptz,p_first boolean
) RETURNS dayu_platform.quant_decision_disposition_projections
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    new_event dayu_platform.quant_decision_disposition_events%ROWTYPE;
    stored_event dayu_platform.quant_decision_disposition_events%ROWTYPE;
    new_projection dayu_platform.quant_decision_disposition_projections%ROWTYPE;
    stored_projection dayu_platform.quant_decision_disposition_projections%ROWTYPE;
    prior_projection dayu_platform.quant_decision_disposition_projections%ROWTYPE;
    source jsonb;
    ordinal integer;
    tag text;
    first_decision text;
    invalid constant text:='O11_BUY_VETO_SLOT_INVALID';
BEGIN
    IF (p_slot.tenant_id,p_slot.experiment_id,p_slot.experiment_version,p_slot.experiment_config_sha256,
        p_slot.decision_batch_id,p_slot.decision_batch_version,p_slot.decision_batch_sha256,p_slot.unit_id,
        p_slot.unit_version,p_slot.unit_sha256,p_slot.candidate_id,p_slot.security_id,p_slot.arm_id,p_slot.arm_code,
        p_slot.execution_window_id) IS DISTINCT FROM
       (p_checkpoint.tenant_id,p_checkpoint.experiment_id,p_checkpoint.experiment_version,p_checkpoint.experiment_config_sha256,
        p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,p_checkpoint.decision_batch_sha256,p_checkpoint.unit_id,
        p_checkpoint.unit_version,p_checkpoint.unit_sha256,p_checkpoint.candidate_id,p_checkpoint.security_id,p_checkpoint.arm_id,
        p_checkpoint.arm_code,p_checkpoint.execution_window_id)
       OR (isfinite(p_stamp) AND isfinite(p_checkpoint.closed_at) AND p_checkpoint.closed_at<=p_stamp) IS NOT TRUE
       OR p_checkpoint.checkpoint_sha256 IS DISTINCT FROM
            dayu_platform._normal_settlement_q048_hash_v1_internal(p_checkpoint)
       OR (p_slot.arm_code,p_checkpoint.state) NOT IN (('Q0','SETTLED'),('A1','NO_EFFECT_CLOSED'),('A2','NO_EFFECT_CLOSED')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    source:=jsonb_build_array(p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version,
        p_checkpoint.checkpoint_sha256,p_checkpoint.row_version,p_checkpoint.state);
    first_decision:=CASE WHEN p_slot.arm_code='Q0' THEN 'TREATMENT_TERMINAL' ELSE 'NO_TRADE' END;

    FOR ordinal IN 0..2 LOOP
        tag:=CASE ordinal WHEN 0 THEN 'SLOT_CREATED' WHEN 1 THEN 'DECISION_BOUND' ELSE 'EFFECT_CLOSED' END;
        new_event:=jsonb_populate_record(NULL::dayu_platform.quant_decision_disposition_events,to_jsonb(p_slot)||
            jsonb_build_object('event_ordinal',ordinal,'occurred_at',p_stamp,
                'from_disposition',coalesce(prior_projection.disposition,'PENDING'),
                'to_disposition',CASE ordinal WHEN 0 THEN 'PENDING' WHEN 1 THEN first_decision ELSE 'EFFECT_CLOSED' END));
        new_event.event_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_DISPOSITION_EVENT_V1',
            jsonb_build_array(tag,coalesce(prior_projection.last_event_sha256::text,'GENESIS'),
                to_jsonb(new_event)-'event_sha256',CASE WHEN ordinal>0 THEN source END));
        new_projection:=jsonb_populate_record(NULL::dayu_platform.quant_decision_disposition_projections,to_jsonb(new_event)||
            jsonb_build_object('row_version',ordinal,'last_event_ordinal',ordinal,'last_event_sha256',new_event.event_sha256,
               'disposition',new_event.to_disposition,'closed_at',CASE WHEN ordinal=2 THEN p_stamp END));
        new_projection.projection_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_DISPOSITION_PROJECTION_V1',
            to_jsonb(new_projection)-'projection_sha256');

        IF p_first THEN
            INSERT INTO dayu_platform.quant_decision_disposition_events AS e SELECT (new_event).*
                RETURNING e.* INTO STRICT stored_event;
            IF ordinal=0 THEN
                INSERT INTO dayu_platform.quant_decision_disposition_projections AS p SELECT (new_projection).*
                    RETURNING p.* INTO STRICT stored_projection;
            ELSE
                UPDATE dayu_platform.quant_decision_disposition_projections p
                SET last_event_ordinal=new_projection.last_event_ordinal,last_event_sha256=new_projection.last_event_sha256,
                    disposition=new_projection.disposition,row_version=new_projection.row_version,
                    closed_at=new_projection.closed_at,projection_sha256=new_projection.projection_sha256
                WHERE (p.tenant_id,p.decision_slot_id,p.row_version,p.last_event_ordinal,
                       p.last_event_sha256,p.disposition,p.projection_sha256)
                    =(p_slot.tenant_id,p_slot.decision_slot_id,prior_projection.row_version,prior_projection.last_event_ordinal,
                      prior_projection.last_event_sha256,prior_projection.disposition,prior_projection.projection_sha256)
                RETURNING p.* INTO STRICT stored_projection;
            END IF;
        ELSE
            SELECT e.* INTO STRICT stored_event FROM dayu_platform.quant_decision_disposition_events e
            WHERE (e.tenant_id,e.decision_slot_id,e.event_ordinal)=(p_slot.tenant_id,p_slot.decision_slot_id,ordinal);
            IF ordinal=2 THEN
                SELECT p.* INTO STRICT stored_projection FROM dayu_platform.quant_decision_disposition_projections p
                WHERE (p.tenant_id,p.decision_slot_id)=(p_slot.tenant_id,p_slot.decision_slot_id);
            END IF;
        END IF;
        IF stored_event IS DISTINCT FROM new_event
           OR ((p_first OR ordinal=2) AND stored_projection IS DISTINCT FROM new_projection) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        prior_projection:=new_projection;
    END LOOP;
    RETURN stored_projection;
EXCEPTION WHEN no_data_found OR too_many_rows OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.stage_o11_buy_veto_batch_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64)
) RETURNS SETOF dayu_platform.quant_decision_disposition_projections
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment_state text;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    slots dayu_platform.quant_decision_slots[];
    slot dayu_platform.quant_decision_slots%ROWTYPE;
    seal dayu_o11_stage.buy_veto_batch_v1%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    locked_checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    slot_root character(64);
    unit_root character(64);
    first_capture boolean;
    ordinal integer;
    invalid constant text:='O11_BUY_VETO_BATCH_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O11_BUY_VETO_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.state INTO STRICT experiment_state FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;
    -- O10 按相同的 Q10→Q13 顺序推进 Q12。O11 只读单元，无需 Q12 更新权。
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash);
    IF (batch.expected_unit_count,batch.eligible_unit_count,batch.ineligible_unit_count,batch.expected_slot_count,
        unit.unit_ordinal,unit.eligibility_result) IS DISTINCT FROM (1,1,0,3,0,'ELIGIBLE') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(s ORDER BY array_position(ARRAY['Q0','A1','A2'],s.arm_code::text)) INTO slots
    FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash);
    IF ARRAY(SELECT s.arm_code::text FROM unnest(slots) s) IS DISTINCT FROM ARRAY['Q0','A1','A2']
       OR EXISTS (SELECT 1 FROM unnest(slots) s WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id)
                    IS DISTINCT FROM (unit.unit_id,unit.unit_version,unit.unit_sha256,unit.candidate_id,unit.security_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    unit_root:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_UNIT_MANIFEST_V1',
        jsonb_build_array(jsonb_build_array(unit.unit_ordinal,unit.unit_sha256)));
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_O11_SLOT_MANIFEST_V1',
        jsonb_agg(jsonb_build_array(s.arm_code,s.slot_sha256) ORDER BY s.ordinality)) INTO slot_root
    FROM unnest(slots) WITH ORDINALITY s;
    IF (batch.slot_manifest_root_sha256,batch.unit_manifest_root_sha256) IS DISTINCT FROM (slot_root,unit_root) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O11_BUY_VETO_INPUT_MANIFEST_MISMATCH';
    END IF;

    SELECT r.* INTO seal FROM dayu_o11_stage.buy_veto_batch_v1 r
    WHERE (r.tenant_id,r.decision_batch_id,r.decision_batch_version)=(p_tenant,p_batch,p_batch_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF (experiment_state,unit.unit_state,batch.input_state,batch.input_row_version,
            batch.execution_state,batch.execution_row_version,batch.execution_failure_code,
            batch.sealed_at,batch.execution_closed_at)
           IS DISTINCT FROM ('RUNNING','ELIGIBLE','INPUT_COMPLETE',1::bigint,'OPEN',0::bigint,NULL,NULL,NULL) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        seal.tenant_id:=p_tenant; seal.experiment_id:=p_experiment; seal.experiment_version:=p_experiment_version;
        seal.experiment_config_sha256:=p_experiment_hash; seal.decision_batch_id:=p_batch;
        seal.decision_batch_version:=p_batch_version; seal.decision_batch_sha256:=p_batch_hash;
        seal.slot_root_sha256:=slot_root; seal.unit_root_sha256:=unit_root;
        seal.checkpoints:=ARRAY[]::dayu_platform.unit_arm_continuation_checkpoints[];
        FOREACH slot IN ARRAY slots LOOP
            checkpoint:=dayu_shadow_execution._read_o11_buy_veto_checkpoint_v1(unit,slot);
            SELECT c.* INTO STRICT locked_checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
            WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)
                =(checkpoint.tenant_id,checkpoint.checkpoint_id,checkpoint.checkpoint_version) FOR UPDATE NOWAIT;
            IF locked_checkpoint IS DISTINCT FROM checkpoint THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            seal.checkpoints:=array_append(seal.checkpoints,locked_checkpoint);
        END LOOP;
        -- 原生终态、Q12/Q13 与三槽读齐、锁定后采样一次，不回填原成交时钟。
        seal.recorded_at:=clock_timestamp();
    ELSIF (seal.experiment_id,seal.experiment_version,seal.experiment_config_sha256,seal.decision_batch_sha256,
              seal.slot_root_sha256,seal.unit_root_sha256,batch.input_state,batch.input_row_version,
              batch.execution_state,batch.execution_row_version,batch.execution_failure_code,batch.sealed_at,
              batch.execution_closed_at)
        IS DISTINCT FROM (p_experiment,p_experiment_version,p_experiment_hash,p_batch_hash,slot_root,unit_root,
              'FROZEN',2::bigint,'ALL_SLOTS_TERMINAL',1::bigint,NULL,seal.recorded_at,seal.recorded_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR ordinal IN 1..3 LOOP
        RETURN NEXT dayu_platform._stage_o11_buy_veto_slot_v1(
            slots[ordinal],seal.checkpoints[ordinal],seal.recorded_at,first_capture);
    END LOOP;
    IF (SELECT count(*) FROM dayu_platform.quant_decision_disposition_events e
        WHERE (e.tenant_id,e.decision_batch_id,e.decision_batch_version)=(p_tenant,p_batch,p_batch_version))<>9
       OR (SELECT count(*) FROM dayu_platform.quant_decision_disposition_projections p
        WHERE (p.tenant_id,p.decision_batch_id,p.decision_batch_version)=(p_tenant,p_batch,p_batch_version))<>3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF first_capture THEN
        UPDATE dayu_platform.quant_decision_batches b
        SET execution_state='ALL_SLOTS_TERMINAL',execution_row_version=1,execution_closed_at=seal.recorded_at
        WHERE (b.tenant_id,b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
               b.input_state,b.input_row_version,b.execution_state,b.execution_row_version)
            =(p_tenant,p_batch,p_batch_version,p_batch_hash,'INPUT_COMPLETE',1,'OPEN',0)
        RETURNING b.* INTO STRICT batch;
        UPDATE dayu_platform.quant_decision_batches b
        SET input_state='FROZEN',input_row_version=2,sealed_at=seal.recorded_at
        WHERE (b.tenant_id,b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
               b.input_state,b.input_row_version,b.execution_state,b.execution_row_version)
            =(p_tenant,p_batch,p_batch_version,p_batch_hash,batch.input_state,batch.input_row_version,
              batch.execution_state,batch.execution_row_version)
        RETURNING b.* INTO STRICT batch;
        INSERT INTO dayu_o11_stage.buy_veto_batch_v1 SELECT (seal).*;
    END IF;
    RETURN;
EXCEPTION
    WHEN lock_not_available THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O11_BUY_VETO_CHECKPOINT_LOCKED';
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O11_BUY_VETO_BATCH_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._stage_o11_buy_veto_slot_v1(
    dayu_platform.quant_decision_slots,dayu_platform.unit_arm_continuation_checkpoints,timestamptz,boolean)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_o11_buy_veto_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._stage_o11_buy_veto_slot_v1(
    dayu_platform.quant_decision_slots,dayu_platform.unit_arm_continuation_checkpoints,timestamptz,boolean),
    dayu_platform.stage_o11_buy_veto_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_o11_buy_veto_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.quant_decision_disposition_events,dayu_platform.quant_decision_disposition_projections
    TO dayu_platform_function_owner;
GRANT UPDATE (last_event_ordinal,last_event_sha256,disposition,row_version,closed_at,projection_sha256)
    ON dayu_platform.quant_decision_disposition_projections TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.quant_decision_batches,dayu_platform.quant_decision_slots TO dayu_platform_function_owner;
GRANT UPDATE (execution_state,execution_row_version,execution_closed_at,input_state,input_row_version,sealed_at)
    ON dayu_platform.quant_decision_batches TO dayu_platform_function_owner;
