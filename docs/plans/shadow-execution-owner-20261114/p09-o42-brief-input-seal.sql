-- O42 V2 隔离候选。保留 V1 函数、原生 Q68/Q72 及其每评价唯一键。
-- V2 的暂行字节域独立于 P09 完整发布合约。
DO $install$
DECLARE
    guard pg_catalog.pg_proc%ROWTYPE;
    relation_name text;
    trigger_name text;
    attachment record;
    invalid constant text:='BRIEF_INPUT_V2_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role',true) IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT guard FROM pg_catalog.pg_proc p
    WHERE p.oid='dayu_platform._guard_brief_input_seal_v1()'::pg_catalog.regprocedure;
    IF guard.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole OR guard.prosecdef
       OR encode(sha256(convert_to(guard.prosrc,'UTF8')),'hex')
          <>'c7c9cf0e206653afc82cccd3ba8f8d20459a1151e9a6615f730c07b2e0d2c897' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOR relation_name,trigger_name IN VALUES
        ('human_decision_brief_inputs','trg_brief_input_seal_v1'),
        ('human_decision_brief_input_items','trg_brief_input_item_seal_v1')
    LOOP
        SELECT t.* INTO attachment
        FROM pg_catalog.pg_trigger t
        WHERE t.tgrelid=to_regclass('dayu_platform.'||relation_name) AND t.tgname=trigger_name;
        IF NOT FOUND OR attachment.tgfoid<>guard.oid OR attachment.tgtype<>31 OR attachment.tgenabled<>'A'
           OR attachment.tgnargs<>0 OR attachment.tgqual IS NOT NULL OR attachment.tgisinternal THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=trigger_name;
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM dayu_platform.human_decision_brief_inputs WHERE brief_input_version=2) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='pre-existing V2';
    END IF;
END;
$install$;

CREATE ROLE dayu_p09_brief_input_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_p09_brief_input_owner;
GRANT SELECT,INSERT ON dayu_platform.human_decision_brief_inputs,dayu_platform.human_decision_brief_input_items
    TO dayu_p09_brief_input_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.human_decision_brief_inputs TO dayu_p09_brief_input_owner;
CREATE POLICY brief_input_v2_owner ON dayu_platform.human_decision_brief_inputs
    TO dayu_p09_brief_input_owner USING (
        tenant_id::text=current_setting('app.tenant_id',true) AND brief_input_version=2)
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true) AND brief_input_version=2);
CREATE POLICY brief_input_item_v2_owner ON dayu_platform.human_decision_brief_input_items
    TO dayu_p09_brief_input_owner USING (
        tenant_id::text=current_setting('app.tenant_id',true) AND brief_input_version=2)
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true) AND brief_input_version=2);
GRANT EXECUTE ON FUNCTION dayu_platform._stage_o15_assert_system_v1(uuid) TO dayu_p09_brief_input_owner;

-- 只受专用写入角色调用。使用既有 owner 的原关系读权限和重复读锁行为。
CREATE FUNCTION dayu_platform._prepare_brief_input_v2(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character
) RETURNS TABLE(planned dayu_platform.human_decision_brief_inputs,
    items dayu_platform.human_decision_brief_input_items[],replayed boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    retained dayu_platform.human_decision_brief_inputs%ROWTYPE;
    captured record;
    observation_at timestamptz;
    policy_hash character(64);
    frame jsonb;
    cuts jsonb;
    latest jsonb;
    member_count bigint;
    open_member_count bigint;
    max_event_ordinal bigint;
    last_incident_commit_at timestamptz;
    last_incident_receipt_at timestamptz;
    source_count bigint[];
    manifest jsonb;
    invalid constant text:='BRIEF_INPUT_SEAL_V2_INVALID';
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
BEGIN
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED');
    SELECT b.* INTO retained FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.horizon_id,b.evaluation_version)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,common.horizon_id,common.evaluation_version);
    replayed:=FOUND;
    IF replayed THEN
        IF (retained.brief_input_version,retained.outcome_snapshot_id,retained.outcome_snapshot_version,retained.outcome_snapshot_sha256)
           IS DISTINCT FROM (2::bigint,p_snapshot,p_snapshot_version,p_snapshot_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_EVALUATION_POLICY_CONFLICT';
        END IF;
        IF (retained.state,retained.row_version,retained.created_at,retained.sealed_at)
           IS DISTINCT FROM ('SEALED',1::bigint,retained.settlement_observation_cutoff_at,retained.settlement_observation_cutoff_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
               k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,retained.knowledge_commit_ordinal,
              retained.knowledge_manifest_root_sha256,retained.knowledge_commit_sha256);
        SELECT k.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.incident_commit_ordinal,
               k.incident_manifest_root_sha256,k.incident_commit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,retained.incident_commit_ordinal,
              retained.incident_manifest_root_sha256,retained.incident_commit_sha256);
        PERFORM dayu_platform._assert_brief_p09_history_capacity_v1(common,settlement,incident);
        observation_at:=retained.settlement_observation_cutoff_at;
        -- 与首次捕获采用同一时间界限，只查留存截点及其前驱。
        SELECT max(k.created_at) INTO last_incident_commit_at
        FROM dayu_platform.human_decision_safety_incident_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
            =(incident.tenant_id,incident.experiment_id,incident.experiment_version,incident.experiment_config_sha256)
          AND k.incident_commit_ordinal<=incident.incident_commit_ordinal;
        SELECT max(greatest(r.created_at,r.observed_at)) INTO last_incident_receipt_at
        FROM dayu_platform.human_decision_safety_incident_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
            =(incident.tenant_id,incident.experiment_id,incident.experiment_version,incident.experiment_config_sha256)
          AND r.incident_commit_ordinal<=incident.incident_commit_ordinal;
    ELSE
        -- 在取样之前由专用捕获函数取得原锁，并验证 Q75/Q78/Q81 封存前缀。
        SELECT * INTO STRICT captured FROM dayu_platform._capture_brief_p09_observation_v2(
            p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha);
        IF common IS DISTINCT FROM captured.common_outcome THEN
            RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_INPUT_SEAL_V2_RETRY';
        END IF;
        settlement:=captured.settlement_cut;
        incident:=captured.incident_cut;
        observation_at:=captured.observation_at;
    END IF;
    IF (isfinite(observation_at) AND observation_at>=greatest(common.as_of_at,common.sealed_at,
             settlement.created_at,incident.created_at,last_incident_commit_at,last_incident_receipt_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.policy_bytes_sha256 INTO STRICT policy_hash FROM dayu_platform._read_brief_policy_authority_v1(common) p;

    frame:=jsonb_build_array(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
        p_snapshot,p_snapshot_version,p_snapshot_sha,common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
        common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version);
    cuts:=jsonb_build_array(dayu_platform.knowledge_timestamp_json_v1(observation_at)::jsonb,
        settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,settlement.knowledge_commit_sha256,
        incident.incident_commit_ordinal,incident.incident_manifest_root_sha256,incident.incident_commit_sha256);

    SELECT count(*),coalesce(max((h.latest_event).event_ordinal),-1),
        coalesce(jsonb_agg(jsonb_build_object(
            'obligation_id',(h.latest_event).obligation_id,'event_ordinal',(h.latest_event).event_ordinal,
            'event_sha256',(h.latest_event).event_sha256,'commit',jsonb_build_object(
                'knowledge_commit_ordinal',(h.latest_event).knowledge_commit_ordinal,
                'knowledge_manifest_root_sha256',(h.latest_event).knowledge_manifest_root_sha256,
                'knowledge_commit_sha256',(h.latest_event).knowledge_commit_sha256))
            ORDER BY (h.latest_event).obligation_id),'[]'::jsonb),
        count(*) FILTER (WHERE (h.latest_event).new_economic_state NOT IN ('SETTLED','REVERSED'))
    INTO member_count,max_event_ordinal,latest,open_member_count
    FROM dayu_platform._read_brief_settlement_recovery_prefix_v1(common,settlement) h;
    IF replayed THEN
        PERFORM dayu_platform._assert_p09_terminal_history_v1(common,settlement);
    END IF;

    planned:=jsonb_populate_record(planned,to_jsonb(common)-'sealed_at');
    planned.brief_input_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V2',frame)::text,'UTF8'));
    planned.brief_input_version:=2;
    planned.settlement_observation_cutoff_at:=observation_at;
    planned.created_at:=observation_at;
    planned.knowledge_commit_ordinal:=settlement.knowledge_commit_ordinal;
    planned.knowledge_manifest_root_sha256:=settlement.knowledge_manifest_root_sha256;
    planned.knowledge_commit_sha256:=settlement.knowledge_commit_sha256;
    planned.incident_commit_ordinal:=incident.incident_commit_ordinal;
    planned.incident_manifest_root_sha256:=incident.incident_manifest_root_sha256;
    planned.incident_commit_sha256:=incident.incident_commit_sha256;
    planned.last_observed_event_ordinal:=max_event_ordinal;
    planned.last_observed_event_manifest_root_sha256:=dayu_platform._outcome_cut_hash_v1(
        'DAYU_STAGED_BRIEF_SETTLEMENT_LATEST_SET_V2',frame||jsonb_build_array(
            jsonb_build_array(settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,
                settlement.knowledge_commit_sha256),cuts->0,member_count,latest));

    WITH sources AS MATERIALIZED (
        SELECT s AS item,array_position(kinds,s.source_kind::text) AS rank
        FROM dayu_platform._read_brief_source_items_v2(common,settlement,incident,observation_at) s
    ), numbered AS MATERIALIZED (
        SELECT rank,jsonb_populate_record(item,jsonb_build_object(
            'created_at',observation_at,'brief_input_id',planned.brief_input_id,'brief_input_version',2,
            'input_item_ordinal',row_number() OVER (ORDER BY rank,(item).source_sha256 COLLATE "C")-1)) AS item
        FROM sources
    ), hashed AS MATERIALIZED (
        SELECT rank,jsonb_populate_record(item,jsonb_build_object('input_item_sha256',
            dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V2',
                frame||jsonb_build_array(cuts,dayu_platform._outcome_projection_json_v1(
                    to_jsonb(item)-ARRAY['brief_input_sha256','input_item_sha256']))))) AS item
        FROM numbered
    )
    SELECT array_agg(h.item ORDER BY (h.item).input_item_ordinal),
        jsonb_agg(jsonb_build_array((h.item).input_item_ordinal,(h.item).source_kind,
            (h.item).source_sha256,(h.item).input_item_sha256) ORDER BY (h.item).input_item_ordinal),
        ARRAY(SELECT (SELECT count(*) FROM numbered n WHERE n.rank=k.ordinality)
              FROM unnest(kinds) WITH ORDINALITY k ORDER BY k.ordinality)
    INTO items,manifest,source_count
    FROM hashed h
    HAVING bool_and(h.rank IS NOT NULL AND (h.item).source_sha256 IS NOT NULL)
       AND count(*)=count(DISTINCT ROW((h.item).source_kind,(h.item).source_sha256));

    IF source_count[5] IS DISTINCT FROM 1::bigint OR source_count[8] IS DISTINCT FROM 1::bigint
       OR source_count[10] IS DISTINCT FROM incident.incident_commit_ordinal
       OR source_count[7] IS DISTINCT FROM open_member_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    planned.portfolio_outcome_item_count:=source_count[1];
    planned.unit_outcome_item_count:=source_count[2];
    planned.pair_delta_item_count:=source_count[3];
    planned.calibration_item_count:=source_count[4];
    planned.cost_set_item_count:=source_count[5];
    planned.continuation_incident_item_count:=source_count[6];
    planned.open_continuation_item_count:=source_count[7];
    planned.policy_snapshot_item_count:=source_count[8];
    planned.assessment_claim_item_count:=source_count[9];
    planned.safety_incident_item_count:=source_count[10];
    planned.billing_status_item_count:=source_count[11];
    planned.expected_item_count:=cardinality(items);
    planned.item_manifest_root_sha256:=dayu_platform._outcome_cut_hash_v1(
        'DAYU_BRIEF_INPUT_MANIFEST_V2',frame||jsonb_build_array(cuts,policy_hash,manifest));
    planned.brief_input_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V2',
        frame||jsonb_build_array(policy_hash,dayu_platform._outcome_projection_json_v1(
            to_jsonb(planned)-ARRAY['brief_input_sha256','state','row_version','sealed_at'])));
    SELECT array_agg(jsonb_populate_record(i,jsonb_build_object('brief_input_sha256',planned.brief_input_sha256))
        ORDER BY i.input_item_ordinal) INTO items FROM unnest(items) i;
    planned.state:='SEALED';
    planned.row_version:=1;
    planned.sealed_at:=observation_at;
    IF replayed AND retained IS DISTINCT FROM planned THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._guard_brief_input_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    -- 专用角色无可登录成员。只有受保护 SQL 入口拥有此角色的 DML 权限。
    IF current_user='dayu_p09_brief_input_owner' THEN
        IF TG_RELID='dayu_platform.human_decision_brief_inputs'::regclass THEN
            IF TG_OP='INSERT' AND (NEW.state='DRAFT' AND NEW.row_version=0 AND NEW.sealed_at IS NULL
                AND isfinite(NEW.created_at) AND NEW.created_at=NEW.settlement_observation_cutoff_at) IS TRUE THEN
                RETURN NEW;
            END IF;
            IF TG_OP='UPDATE' AND (OLD.state='DRAFT' AND OLD.row_version=0 AND NEW.state='SEALED'
                AND NEW.row_version=1 AND NEW.sealed_at=OLD.created_at
                AND to_jsonb(NEW)-ARRAY['state','row_version','sealed_at']
                    =to_jsonb(OLD)-ARRAY['state','row_version','sealed_at']) IS TRUE THEN
                RETURN NEW;
            END IF;
        ELSIF TG_RELID='dayu_platform.human_decision_brief_input_items'::regclass AND TG_OP='INSERT' THEN
            PERFORM 1 FROM dayu_platform.human_decision_brief_inputs b
            WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.state,b.row_version)
                =(NEW.tenant_id,NEW.brief_input_id,2,NEW.brief_input_sha256,'DRAFT',0)
              AND NEW.created_at=b.created_at AND NEW.input_item_ordinal<b.expected_item_count;
            IF FOUND THEN RETURN NEW; END IF;
        END IF;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_IMMUTABLE';
END;
$body$;

CREATE FUNCTION dayu_platform.seal_human_decision_brief_inputs_v2(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character
) RETURNS dayu_platform.human_decision_brief_inputs
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected record;
    draft dayu_platform.human_decision_brief_inputs;
    physical dayu_platform.human_decision_brief_input_items[];
    saved dayu_platform.human_decision_brief_inputs;
    constraint_name text;
    invalid constant text:='BRIEF_INPUT_SEAL_V2_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_INPUT_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT * INTO STRICT expected FROM dayu_platform._prepare_brief_input_v2(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha);
    IF NOT expected.replayed THEN
        draft:=expected.planned;
        draft.state:='DRAFT';
        draft.row_version:=0;
        draft.sealed_at:=NULL;
        INSERT INTO dayu_platform.human_decision_brief_inputs SELECT (draft).*;
        INSERT INTO dayu_platform.human_decision_brief_input_items
        SELECT i.* FROM unnest(expected.items::dayu_platform.human_decision_brief_input_items[]) i;
    END IF;
    SELECT array_agg(i ORDER BY i.input_item_ordinal) INTO physical
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
        =(p_tenant,(expected.planned).brief_input_id,2);
    IF physical IS DISTINCT FROM expected.items THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF expected.replayed THEN
        RETURN expected.planned;
    END IF;
    UPDATE dayu_platform.human_decision_brief_inputs b
    SET state='SEALED',row_version=1,sealed_at=draft.created_at
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.state,b.row_version)
        =(p_tenant,draft.brief_input_id,2,draft.brief_input_sha256,'DRAFT',0)
    RETURNING b.* INTO STRICT saved;
    IF saved IS DISTINCT FROM expected.planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN saved;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN unique_violation THEN
    GET STACKED DIAGNOSTICS constraint_name=CONSTRAINT_NAME;
    IF constraint_name NOT IN ('uq_brief_input_one_evaluation_v1','pk_human_decision_brief_inputs') THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_INPUT_SEAL_V2_RETRY';
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_INPUT_SEAL_V2_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_brief_input_v2() OWNER TO dayu_p09_brief_input_owner;
ALTER FUNCTION dayu_platform.seal_human_decision_brief_inputs_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_p09_brief_input_owner;
REVOKE ALL ON FUNCTION dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character),
    dayu_platform._guard_brief_input_v2(),
    dayu_platform.seal_human_decision_brief_inputs_v2(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_p09_brief_input_owner;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_human_decision_brief_inputs_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;

-- 旧触发器函数仍按旧字节执行。旧行的 UPDATE/DELETE 按 OLD 分发。
DO $attach$
DECLARE
    relation_name text;
    legacy_name text;
    action record;
BEGIN
    FOR relation_name,legacy_name IN VALUES
        ('human_decision_brief_inputs','trg_brief_input_seal_v1'),
        ('human_decision_brief_input_items','trg_brief_input_item_seal_v1')
    LOOP
        EXECUTE format('DROP TRIGGER %I ON dayu_platform.%I',legacy_name,relation_name);
        FOR action IN SELECT * FROM (VALUES
            ('trg_brief_input_insert_legacy','INSERT','NEW.brief_input_version IS DISTINCT FROM 2','_guard_brief_input_seal_v1'),
            ('trg_brief_input_mutate_legacy','UPDATE OR DELETE','OLD.brief_input_version IS DISTINCT FROM 2','_guard_brief_input_seal_v1'),
            ('trg_brief_input_insert_v2','INSERT','NEW.brief_input_version = 2','_guard_brief_input_v2'),
            ('trg_brief_input_mutate_v2','UPDATE OR DELETE','OLD.brief_input_version = 2','_guard_brief_input_v2')
        ) a(trigger_name,event,condition,guard_name)
        LOOP
            EXECUTE format('CREATE TRIGGER %I BEFORE %s ON dayu_platform.%I FOR EACH ROW WHEN (%s) EXECUTE FUNCTION dayu_platform.%I()',
                action.trigger_name,action.event,relation_name,action.condition,action.guard_name);
            EXECUTE format('ALTER TABLE dayu_platform.%I ENABLE ALWAYS TRIGGER %I',relation_name,action.trigger_name);
        END LOOP;
    END LOOP;
END;
$attach$;
