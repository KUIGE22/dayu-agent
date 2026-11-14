-- O42 accepts only a SEALED native Q53 locator. Q68 and Q72 are published together.
-- Evaluation numbers are allocated per horizon by the native Q88 boundary.
CREATE UNIQUE INDEX uq_brief_input_one_evaluation_v1
    ON dayu_platform.human_decision_brief_inputs
    (tenant_id,experiment_id,experiment_version,experiment_config_sha256,horizon_id,evaluation_version);

CREATE FUNCTION dayu_platform._read_brief_source_items_v1(
    common dayu_platform.common_outcome_snapshots,
    settlement dayu_platform.settlement_knowledge_commits,
    incident dayu_platform.human_decision_safety_incident_commits
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE sql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT s.* FROM dayu_platform._read_outcome_brief_typed_items_v1(
        common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256) s
    UNION ALL
    SELECT s.* FROM dayu_platform._read_brief_billing_items_v1(
        common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256) s
    UNION ALL
    SELECT s.* FROM dayu_platform._read_brief_assessment_claim_items_v1(
        common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256) s
    UNION ALL
    SELECT s.* FROM dayu_platform._read_brief_continuation_items_v1(common,settlement,common.as_of_at) s
    UNION ALL
    SELECT s.* FROM dayu_platform._read_brief_safety_incident_items_v1(common,incident) s;
$body$;

CREATE FUNCTION dayu_platform._brief_settlement_event_manifest_v1(
    settlement dayu_platform.settlement_knowledge_commits
) RETURNS TABLE(last_ordinal bigint,event_manifest jsonb)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT coalesce(max(e.event_ordinal),-1),coalesce(jsonb_agg(jsonb_build_array(
               e.knowledge_commit_ordinal,e.event_ordinal,e.obligation_id,e.event_sha256,
               e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256)
           ORDER BY e.knowledge_commit_ordinal),'[]'::jsonb)
    FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(settlement.tenant_id,settlement.experiment_id,settlement.experiment_version,settlement.experiment_config_sha256)
      AND e.knowledge_commit_ordinal<=settlement.knowledge_commit_ordinal;
$body$;

-- The shared owner cannot seal an incomplete physical child set through raw DML.
CREATE FUNCTION dayu_platform._guard_brief_input_seal_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    item_rows bigint;
    first_ordinal integer;
    last_ordinal integer;
    counts bigint[];
    manifest jsonb;
    frame jsonb;
    cut_frame jsonb;
    policy_hash character(64);
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    events record;
    item_writer_columns constant text[]:=ARRAY[
        'brief_input_id','brief_input_version','brief_input_sha256','input_item_ordinal','input_item_sha256','created_at'];
BEGIN
    IF current_user='dayu_platform_function_owner' THEN
        IF TG_TABLE_NAME='human_decision_brief_inputs' THEN
            IF TG_OP='INSERT' AND (NEW.state='DRAFT' AND NEW.row_version=0
               AND NEW.sealed_at IS NULL AND isfinite(NEW.created_at)) IS TRUE THEN
                RETURN NEW;
            END IF;
            IF TG_OP='UPDATE' AND (OLD.state='DRAFT' AND OLD.row_version=0
               AND NEW.state='SEALED' AND NEW.row_version=1
               AND isfinite(NEW.sealed_at) AND NEW.sealed_at>=NEW.created_at
               AND to_jsonb(NEW)-ARRAY['state','row_version','sealed_at']
                   =to_jsonb(OLD)-ARRAY['state','row_version','sealed_at']) IS TRUE THEN
                SELECT count(*),min(i.input_item_ordinal),max(i.input_item_ordinal),ARRAY[
                    count(*) FILTER (WHERE i.source_kind='PORTFOLIO_OUTCOME'),
                    count(*) FILTER (WHERE i.source_kind='UNIT_OUTCOME'),
                    count(*) FILTER (WHERE i.source_kind='PAIR_COMPARISON'),
                    count(*) FILTER (WHERE i.source_kind='CALIBRATION'),
                    count(*) FILTER (WHERE i.source_kind='COST_SET'),
                    count(*) FILTER (WHERE i.source_kind='CONTINUATION_INCIDENT'),
                    count(*) FILTER (WHERE i.source_kind='OPEN_CONTINUATION'),
                    count(*) FILTER (WHERE i.source_kind='POLICY_SNAPSHOT'),
                    count(*) FILTER (WHERE i.source_kind='ASSESSMENT_CLAIM'),
                    count(*) FILTER (WHERE i.source_kind='SAFETY_INCIDENT'),
                    count(*) FILTER (WHERE i.source_kind='BILLING_STATUS')],
                    jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256)
                        ORDER BY i.input_item_ordinal)
                INTO item_rows,first_ordinal,last_ordinal,counts,manifest
                FROM dayu_platform.human_decision_brief_input_items i
                WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
                    =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
                IF item_rows IS DISTINCT FROM NEW.expected_item_count OR first_ordinal IS DISTINCT FROM 0
                    OR last_ordinal IS DISTINCT FROM NEW.expected_item_count-1
                    OR counts IS DISTINCT FROM ARRAY[NEW.portfolio_outcome_item_count::bigint,NEW.unit_outcome_item_count,
                        NEW.pair_delta_item_count,NEW.calibration_item_count,NEW.cost_set_item_count,
                        NEW.continuation_incident_item_count,NEW.open_continuation_item_count,NEW.policy_snapshot_item_count,
                        NEW.assessment_claim_item_count,NEW.safety_incident_item_count,NEW.billing_status_item_count] THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_SEAL_INVALID';
                END IF;
                SELECT s.* INTO STRICT common
                FROM dayu_platform.common_outcome_snapshots s
                WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
                    s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,
                    s.horizon_id,s.cost_cutoff_at,s.cost_set_id,s.cost_set_version,s.cost_set_sha256,s.evaluation_version)
                    =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
                        NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256,
                        NEW.horizon_id,NEW.cost_cutoff_at,NEW.cost_set_id,NEW.cost_set_version,NEW.cost_set_sha256,
                        NEW.evaluation_version) AND s.as_of_at=NEW.settlement_observation_cutoff_at;
                SELECT p.policy_bytes_sha256 INTO STRICT policy_hash
                FROM dayu_platform._read_brief_policy_authority_v1(common) p;
                -- Fresh sealing must use both locked current cuts. The recorded
                -- historical candidate's replay never executes this UPDATE.
                settlement:=dayu_platform._capture_brief_settlement_cut_v1(common);
                incident:=dayu_platform._capture_brief_incident_cut_v1(common);
                IF ROW(NEW.knowledge_commit_ordinal,NEW.knowledge_manifest_root_sha256,NEW.knowledge_commit_sha256,
                        NEW.incident_commit_ordinal,NEW.incident_manifest_root_sha256,NEW.incident_commit_sha256)
                   IS DISTINCT FROM
                   ROW(settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,
                        settlement.knowledge_commit_sha256,incident.incident_commit_ordinal,
                        incident.incident_manifest_root_sha256,incident.incident_commit_sha256) THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_SEAL_INVALID';
                END IF;
                IF EXISTS (
                    WITH expected AS MATERIALIZED (
                        SELECT to_jsonb(i)-item_writer_columns AS value
                        FROM dayu_platform._read_brief_source_items_v1(common,settlement,incident) i
                    ), actual AS MATERIALIZED (
                        SELECT to_jsonb(i)-item_writer_columns AS value
                        FROM dayu_platform.human_decision_brief_input_items i
                        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
                            =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version)
                    )
                    (SELECT value FROM expected EXCEPT ALL SELECT value FROM actual)
                    UNION ALL
                    (SELECT value FROM actual EXCEPT ALL SELECT value FROM expected)
                ) THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_SEAL_INVALID';
                END IF;
                frame:=jsonb_build_array(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,
                    NEW.experiment_config_sha256,NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,
                    NEW.outcome_snapshot_sha256,NEW.horizon_id,
                    dayu_platform.knowledge_timestamp_json_v1(NEW.cost_cutoff_at)::jsonb,
                    NEW.cost_set_id,NEW.cost_set_version,NEW.cost_set_sha256,NEW.evaluation_version);
                cut_frame:=jsonb_build_array(
                    dayu_platform.knowledge_timestamp_json_v1(NEW.settlement_observation_cutoff_at)::jsonb,
                    NEW.knowledge_commit_ordinal,NEW.knowledge_manifest_root_sha256,NEW.knowledge_commit_sha256,
                    NEW.incident_commit_ordinal,NEW.incident_manifest_root_sha256,NEW.incident_commit_sha256);
                SELECT e.* INTO STRICT events FROM dayu_platform._brief_settlement_event_manifest_v1(settlement) e;
                IF NEW.last_observed_event_ordinal IS DISTINCT FROM events.last_ordinal
                   OR NEW.last_observed_event_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                       'DAYU_BRIEF_SETTLEMENT_EVENTS_V1',frame||jsonb_build_array(cut_frame,events.event_manifest))
                   OR NEW.incident_commit_ordinal IS DISTINCT FROM counts[10]
                   OR EXISTS (
                       SELECT 1 FROM dayu_platform.human_decision_brief_input_items i
                       WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
                           =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version)
                         AND (i.created_at IS DISTINCT FROM NEW.created_at
                            OR i.input_item_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                               'DAYU_BRIEF_INPUT_ITEM_V1',frame||jsonb_build_array(cut_frame,
                                   dayu_platform._outcome_projection_json_v1(
                                       to_jsonb(i)-ARRAY['brief_input_sha256','input_item_sha256']))))
                   )
                   OR NEW.item_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                       'DAYU_BRIEF_INPUT_MANIFEST_V1',frame||jsonb_build_array(cut_frame,policy_hash,manifest))
                   OR NEW.brief_input_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',
                       frame||jsonb_build_array(policy_hash,dayu_platform._outcome_projection_json_v1(
                           to_jsonb(NEW)-ARRAY['brief_input_sha256','state','row_version','sealed_at']))) THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_SEAL_INVALID';
                END IF;
                RETURN NEW;
            END IF;
        ELSIF TG_OP='INSERT' THEN
            PERFORM 1 FROM dayu_platform.human_decision_brief_inputs b
            WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
                   b.outcome_snapshot_id,b.outcome_snapshot_version,b.outcome_snapshot_sha256,
                   b.horizon_id,b.cost_cutoff_at,b.cost_set_id,b.cost_set_version,b.cost_set_sha256,b.evaluation_version,
                   b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
                  NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256,
                  NEW.horizon_id,NEW.cost_cutoff_at,NEW.cost_set_id,NEW.cost_set_version,NEW.cost_set_sha256,
                  NEW.evaluation_version,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256)
              AND (b.state,b.row_version)=('DRAFT',0)
              AND NEW.input_item_ordinal<b.expected_item_count
            FOR UPDATE;
            IF FOUND THEN RETURN NEW; END IF;
        END IF;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_IMMUTABLE';
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_INPUT_SEAL_INVALID';
END;
$body$;

CREATE TRIGGER trg_brief_input_seal_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.human_decision_brief_inputs FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._guard_brief_input_seal_v1();
CREATE TRIGGER trg_brief_input_item_seal_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.human_decision_brief_input_items FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._guard_brief_input_seal_v1();
CREATE TRIGGER trg_brief_input_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.human_decision_brief_inputs FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_platform._guard_brief_input_seal_v1();
CREATE TRIGGER trg_brief_input_item_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.human_decision_brief_input_items FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_platform._guard_brief_input_seal_v1();
ALTER TABLE dayu_platform.human_decision_brief_inputs ENABLE ALWAYS TRIGGER trg_brief_input_seal_v1;
ALTER TABLE dayu_platform.human_decision_brief_inputs ENABLE ALWAYS TRIGGER trg_brief_input_no_truncate_v1;
ALTER TABLE dayu_platform.human_decision_brief_input_items ENABLE ALWAYS TRIGGER trg_brief_input_item_seal_v1;
ALTER TABLE dayu_platform.human_decision_brief_input_items ENABLE ALWAYS TRIGGER trg_brief_input_item_no_truncate_v1;

CREATE FUNCTION dayu_platform.seal_human_decision_brief_inputs_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character(64)
) RETURNS dayu_platform.human_decision_brief_inputs
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    retained dayu_platform.human_decision_brief_inputs%ROWTYPE;
    candidate dayu_platform.human_decision_brief_inputs%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    items dayu_platform.human_decision_brief_input_items[]:=ARRAY[]::dayu_platform.human_decision_brief_input_items[];
    physical dayu_platform.human_decision_brief_input_items[];
    policy_bytes character(64);
    frame jsonb;
    event_manifest jsonb;
    item_manifest jsonb;
    cut_frame jsonb;
    kind_rank integer;
    counts integer[]:=array_fill(0,ARRAY[11]);
    replay boolean;
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
    invalid constant text:='BRIEF_INPUT_SEAL_INVALID';
    constraint_name text;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_INPUT_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND p.state='SEALED'
    FOR SHARE OF p;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    -- O33 and its retained continuation checks take Q09, Q10 and Q53 in this order.
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND e.state IN ('FROZEN','EVALUATED')
    FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.quant_experiments e USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED')
      AND isfinite(s.as_of_at) AND isfinite(s.sealed_at)
    FOR UPDATE OF s;
    PERFORM 1 FROM dayu_platform.model_cost_sets c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,common.horizon_id,common.cost_cutoff_at,
          common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version)
      AND (c.state,c.row_version)=('SEALED',1) AND isfinite(c.sealed_at) AND c.sealed_at<=common.cut_sealed_at
    FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT p.policy_bytes_sha256 INTO STRICT policy_bytes
    FROM dayu_platform._read_brief_policy_authority_v1(common) p;

    SELECT b.* INTO retained FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.horizon_id,b.evaluation_version)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,common.horizon_id,common.evaluation_version);
    replay:=FOUND;
    IF replay THEN
        IF ROW(retained.outcome_snapshot_id,retained.outcome_snapshot_version,retained.outcome_snapshot_sha256,
               retained.evaluation_policy_sha256,retained.brief_policy_version,retained.brief_policy_sha256,
               retained.billing_limitation_mode)
           IS DISTINCT FROM
           ROW(p_snapshot,p_snapshot_version,p_snapshot_sha,common.evaluation_policy_sha256,
               common.brief_policy_version,common.brief_policy_sha256,common.billing_limitation_mode) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_EVALUATION_POLICY_CONFLICT';
        END IF;
        IF (retained.state='SEALED' AND retained.row_version=1 AND isfinite(retained.created_at)
            AND isfinite(retained.sealed_at) AND retained.sealed_at>=retained.created_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
               k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,retained.knowledge_commit_ordinal,
              retained.knowledge_manifest_root_sha256,retained.knowledge_commit_sha256);
        SELECT k.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
               k.incident_commit_ordinal,k.incident_manifest_root_sha256,k.incident_commit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,retained.incident_commit_ordinal,
              retained.incident_manifest_root_sha256,retained.incident_commit_sha256);
    ELSE
        -- Canonical order: Q79 before Q82. Business time is inherited from Q53.
        settlement:=dayu_platform._capture_brief_settlement_cut_v1(common);
        incident:=dayu_platform._capture_brief_incident_cut_v1(common);
    END IF;

    frame:=jsonb_build_array(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
        p_snapshot,p_snapshot_version,p_snapshot_sha,common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
        common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version);
    cut_frame:=jsonb_build_array(
        dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
        settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,settlement.knowledge_commit_sha256,
        incident.incident_commit_ordinal,incident.incident_manifest_root_sha256,incident.incident_commit_sha256);
    candidate:=jsonb_populate_record(candidate,to_jsonb(common)-'sealed_at');
    candidate.brief_input_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V1',frame)::text,'UTF8'));
    candidate.brief_input_version:=1;
    candidate.settlement_observation_cutoff_at:=common.as_of_at;
    candidate.knowledge_commit_ordinal:=settlement.knowledge_commit_ordinal;
    candidate.knowledge_manifest_root_sha256:=settlement.knowledge_manifest_root_sha256;
    candidate.knowledge_commit_sha256:=settlement.knowledge_commit_sha256;
    candidate.incident_commit_ordinal:=incident.incident_commit_ordinal;
    candidate.incident_manifest_root_sha256:=incident.incident_manifest_root_sha256;
    candidate.incident_commit_sha256:=incident.incident_commit_sha256;

    -- Verify the whole retained Q75/Q78 prefix before hashing the ordered event universe.
    PERFORM 1 FROM dayu_platform._read_brief_settlement_cut_v1(common,settlement);
    SELECT e.last_ordinal,e.event_manifest
        INTO STRICT candidate.last_observed_event_ordinal,event_manifest
    FROM dayu_platform._brief_settlement_event_manifest_v1(settlement) e;
    candidate.last_observed_event_manifest_root_sha256:=dayu_platform._outcome_cut_hash_v1(
        'DAYU_BRIEF_SETTLEMENT_EVENTS_V1',frame||jsonb_build_array(cut_frame,event_manifest));

    candidate.created_at:=CASE WHEN replay THEN retained.created_at ELSE clock_timestamp() END;
    IF (candidate.created_at>=greatest(common.sealed_at,settlement.created_at,incident.created_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR item IN
        SELECT s.* FROM dayu_platform._read_brief_source_items_v1(common,settlement,incident) s
        ORDER BY array_position(kinds,s.source_kind::text),s.source_sha256 COLLATE "C"
    LOOP
        kind_rank:=array_position(kinds,item.source_kind::text);
        IF kind_rank IS NULL OR item.source_sha256 IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        counts[kind_rank]:=counts[kind_rank]+1;
        item.created_at:=candidate.created_at;
        item.brief_input_id:=candidate.brief_input_id;
        item.brief_input_version:=candidate.brief_input_version;
        item.input_item_ordinal:=cardinality(items);
        IF item.input_item_ordinal>0 AND (items[item.input_item_ordinal]).source_kind=item.source_kind
            AND (items[item.input_item_ordinal]).source_sha256=item.source_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        item.input_item_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V1',
            frame||jsonb_build_array(cut_frame,dayu_platform._outcome_projection_json_v1(
                to_jsonb(item)-ARRAY['brief_input_sha256','input_item_sha256'])));
        items:=array_append(items,item);
    END LOOP;
    IF counts[5]<>1 OR counts[8]<>1 OR counts[10]::bigint<>incident.incident_commit_ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    candidate.portfolio_outcome_item_count:=counts[1];
    candidate.unit_outcome_item_count:=counts[2];
    candidate.pair_delta_item_count:=counts[3];
    candidate.calibration_item_count:=counts[4];
    candidate.cost_set_item_count:=counts[5];
    candidate.continuation_incident_item_count:=counts[6];
    candidate.open_continuation_item_count:=counts[7];
    candidate.policy_snapshot_item_count:=counts[8];
    candidate.assessment_claim_item_count:=counts[9];
    candidate.safety_incident_item_count:=counts[10];
    candidate.billing_status_item_count:=counts[11];
    candidate.expected_item_count:=cardinality(items);
    SELECT jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256) ORDER BY i.input_item_ordinal)
        INTO item_manifest FROM unnest(items) i;
    candidate.item_manifest_root_sha256:=dayu_platform._outcome_cut_hash_v1(
        'DAYU_BRIEF_INPUT_MANIFEST_V1',frame||jsonb_build_array(cut_frame,policy_bytes,item_manifest));
    candidate.brief_input_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',
        frame||jsonb_build_array(policy_bytes,dayu_platform._outcome_projection_json_v1(
            to_jsonb(candidate)-ARRAY['brief_input_sha256','state','row_version','sealed_at'])));
    SELECT array_agg(jsonb_populate_record(i,jsonb_build_object('brief_input_sha256',candidate.brief_input_sha256))
        ORDER BY i.input_item_ordinal) INTO items FROM unnest(items) i;
    IF NOT replay THEN
        candidate.state:='DRAFT';
        candidate.row_version:=0;
        INSERT INTO dayu_platform.human_decision_brief_inputs SELECT (candidate).*;
        INSERT INTO dayu_platform.human_decision_brief_input_items SELECT i.* FROM unnest(items) i;
    END IF;
    SELECT array_agg(i ORDER BY i.input_item_ordinal) INTO physical
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
        =(candidate.tenant_id,candidate.brief_input_id,candidate.brief_input_version);
    IF physical IS DISTINCT FROM items THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF replay THEN
        candidate.state:='SEALED';
        candidate.row_version:=1;
        candidate.sealed_at:=retained.sealed_at;
        IF candidate IS DISTINCT FROM retained THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN retained;
    END IF;
    UPDATE dayu_platform.human_decision_brief_inputs b
    SET state='SEALED',row_version=1,sealed_at=clock_timestamp()
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.state,b.row_version)
        =(candidate.tenant_id,candidate.brief_input_id,candidate.brief_input_version,candidate.brief_input_sha256,'DRAFT',0)
    RETURNING b.* INTO STRICT retained;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN unique_violation THEN
    GET STACKED DIAGNOSTICS constraint_name=CONSTRAINT_NAME;
    IF constraint_name NOT IN ('uq_brief_input_one_evaluation_v1','pk_human_decision_brief_inputs') THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_INPUT_SEAL_RETRY';
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BRIEF_INPUT_SEAL_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_source_items_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._brief_settlement_event_manifest_v1(dayu_platform.settlement_knowledge_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_brief_input_seal_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_human_decision_brief_inputs_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_source_items_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits),
    dayu_platform._brief_settlement_event_manifest_v1(dayu_platform.settlement_knowledge_commits),
    dayu_platform._guard_brief_input_seal_v1(),
    dayu_platform.seal_human_decision_brief_inputs_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.seal_human_decision_brief_inputs_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.human_decision_brief_inputs,dayu_platform.human_decision_brief_input_items
    TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.human_decision_brief_inputs TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.model_cost_sets TO dayu_platform_function_owner;
