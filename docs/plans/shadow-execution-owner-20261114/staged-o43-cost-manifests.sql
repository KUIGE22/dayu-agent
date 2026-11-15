-- Staged O43 projection. The outer owner provides the persisted Q88 and serializes
-- a fresh cut under Q10 then Q87. This reader also serves a retained Q88 on ACK replay.
CREATE FUNCTION dayu_platform._plan_staged_cost_set_v1(p_boundary dayu_platform.model_cost_knowledge_cuts)
RETURNS TABLE(cost_set dayu_platform.model_cost_sets, entries dayu_platform.model_cost_set_entries[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog, pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    boundary dayu_platform.model_cost_knowledge_cuts;
    experiment record;
    member record;
    resolution dayu_platform.model_invocation_cost_resolutions;
    allocation record;
    source dayu_platform.experiment_cost_allocation_entries;
    entry dayu_platform.model_cost_set_entries;
    scope_bytes bytea;
    population_members text[] := ARRAY[]::text[];
    entry_members text[] := ARRAY[]::text[];
    population_count bigint := 0;
    entry_count bigint := 0;
    source_count bigint;
    total numeric := 0;
    scope_error constant text := 'COST_SET_POLICY_APPLICABILITY_INVALID';
    manifest_error constant text := 'COST_SET_MANIFEST_CONSTRAINT_VIOLATION';
    cut_error constant text := 'COST_RESOLUTION_KNOWLEDGE_CUT_INVALID';
BEGIN
    SELECT c.* INTO boundary FROM dayu_platform.model_cost_knowledge_cuts c
    WHERE (c.tenant_id,c.cost_knowledge_cut_id,c.cost_knowledge_cut_version)=
          (p_boundary.tenant_id,p_boundary.cost_knowledge_cut_id,p_boundary.cost_knowledge_cut_version);
    IF NOT FOUND OR boundary IS DISTINCT FROM p_boundary
       OR boundary.tenant_id IS DISTINCT FROM current_setting('app.tenant_id',true)::uuid
       OR boundary.cost_cutoff_at IS DISTINCT FROM boundary.cut_observed_at
       OR boundary.cost_cutoff_at IS DISTINCT FROM boundary.created_at
       OR NOT EXISTS (
           SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits g
           WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,
                  g.cost_knowledge_commit_ordinal,g.cost_knowledge_manifest_root_sha256,g.cost_knowledge_commit_sha256)=
                 (boundary.tenant_id,boundary.experiment_id,boundary.experiment_version,boundary.experiment_config_sha256,
                  boundary.cost_knowledge_commit_ordinal,boundary.cost_knowledge_manifest_root_sha256,
                  boundary.cost_knowledge_commit_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=cut_error;
    END IF;
    IF boundary.request_identity_sha256 IS DISTINCT FROM encode(sha256(dayu_platform.model_cost_request_preimage_v1(
        boundary.tenant_id,boundary.experiment_id,boundary.experiment_version,boundary.horizon_id,
        boundary.evaluation_version,boundary.idempotency_request_id)),'hex')::character(64) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COST_SET_REQUEST_IDENTITY_CONFLICT';
    END IF;

    SELECT e.cost_base_currency,e.cost_allocation_policy_version,e.cost_allocation_policy_sha256,
           e.cost_recipient_manifest_sha256,e.shared_pool_recipient_id,e.shared_pool_recipient_sha256,
           e.positive_cost_weight_recipient_count
    INTO experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.horizon_id)=
          (boundary.tenant_id,boundary.experiment_id,boundary.experiment_version,
           boundary.experiment_config_sha256,boundary.horizon_id)
      AND e.state<>'DRAFT';
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=scope_error;
    END IF;

    cost_set:=jsonb_populate_record(NULL::dayu_platform.model_cost_sets,
        to_jsonb(boundary)||to_jsonb(experiment)||jsonb_build_object(
            'state','SEALED','row_version',1,'sealed_at',boundary.cost_cutoff_at));
    entries:=ARRAY[]::dayu_platform.model_cost_set_entries[];
    scope_bytes:=convert_to('['
        ||'{"column":"tenant_id","pg_type":"uuid","value":'
        ||dayu_platform.cost_provider_uuid_value_json_v1(cost_set.tenant_id)||'},'
        ||'{"column":"experiment_id","pg_type":"uuid","value":'
        ||dayu_platform.cost_provider_uuid_value_json_v1(cost_set.experiment_id)||'},'
        ||'{"column":"experiment_version","pg_type":"bigint","value":'
        ||dayu_platform.cost_provider_i64_value_json_v1(cost_set.experiment_version)||'},'
        ||'{"column":"experiment_config_sha256","pg_type":"char(64)","value":'
        ||dayu_platform.cost_provider_bpchar_value_json_v1(cost_set.experiment_config_sha256)||'},'
        ||'{"column":"cost_set_id","pg_type":"uuid","value":'
        ||dayu_platform.cost_provider_uuid_value_json_v1(cost_set.cost_set_id)||'},'
        ||'{"column":"cost_set_version","pg_type":"bigint","value":'
        ||dayu_platform.cost_provider_i64_value_json_v1(cost_set.cost_set_version)||'},'
        ||'{"column":"horizon_id","pg_type":"varchar(48)","value":'
        ||dayu_platform.cost_provider_text_value_json_v1(cost_set.horizon_id)||'},'
        ||'{"column":"evaluation_version","pg_type":"bigint","value":'
        ||dayu_platform.cost_provider_i64_value_json_v1(cost_set.evaluation_version)||'},'
        ||'{"column":"cost_cutoff_at","pg_type":"timestamptz","value":'
        ||dayu_platform.cost_provider_timestamp_value_json_v1(cost_set.cost_cutoff_at)||'}]','UTF8');

    IF EXISTS (
        SELECT 1 FROM dayu_platform.quant_decision_batches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256)=
              (cost_set.tenant_id,cost_set.experiment_id,cost_set.experiment_version,cost_set.experiment_config_sha256)
          AND b.input_state='FROZEN' AND b.eligible_unit_count IS DISTINCT FROM (
              SELECT count(*) FROM dayu_platform.quant_experiment_units u
              WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                     u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)=
                    (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
                     b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
                AND u.eligibility_result='ELIGIBLE')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COST_SET_PRIMARY_ACCOUNTING_UNIVERSE_INVALID';
    END IF;

    FOR member IN
        SELECT i.invocation_id,i.invocation_version,i.intent_sha256,
               i.model_policy_version,i.pricing_snapshot_id,i.pricing_snapshot_version,i.pricing_snapshot_sha256,
               i.provider_billing_account_id,i.provider_account_version,i.provider_account_digest,
               i.route_digest,i.logical_model,i.physical_model,
               count(i.invocation_id) OVER (PARTITION BY u.decision_batch_id,u.decision_batch_version,
                   u.unit_id,u.unit_version) AS primary_count,
               convert_to(dayu_platform.model_cost_population_unit_fields_v1(
                   u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                   u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
                   u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id),'UTF8') AS unit_fields
        FROM dayu_platform.quant_decision_batches b
        JOIN dayu_platform.quant_experiment_units u
          ON (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
              u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)=
             (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
              b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        LEFT JOIN dayu_platform.agent_research_invocations i
          ON (i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
              i.decision_batch_id,i.decision_batch_version,i.decision_batch_sha256,
              i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id)=
             (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
              u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
              u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
         AND i.role='PRIMARY'
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256)=
              (cost_set.tenant_id,cost_set.experiment_id,cost_set.experiment_version,cost_set.experiment_config_sha256)
          AND b.input_state='FROZEN' AND u.eligibility_result='ELIGIBLE'
        ORDER BY unit_fields
    LOOP
        IF member.primary_count<>1 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COST_SET_PRIMARY_ACCOUNTING_UNIVERSE_INVALID';
        END IF;
        IF population_count>=2147483647 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=manifest_error;
        END IF;
        population_members:=array_append(population_members,'{"invocation_fields":'
            ||dayu_platform.model_cost_population_invocation_fields_v1(
                member.invocation_id,member.invocation_version,member.intent_sha256,
                member.model_policy_version,member.pricing_snapshot_id,member.pricing_snapshot_version,
                member.pricing_snapshot_sha256,member.provider_billing_account_id,member.provider_account_version,
                member.provider_account_digest,member.route_digest,member.logical_model,member.physical_model)
            ||',"ordinal":'||population_count::text||',"unit_fields":'||convert_from(member.unit_fields,'UTF8')||'}');
        population_count:=population_count+1;

        SELECT r.* INTO STRICT resolution FROM dayu_platform.model_invocation_cost_resolutions r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
               r.invocation_id,r.invocation_version,r.intent_sha256)=
              (cost_set.tenant_id,cost_set.experiment_id,cost_set.experiment_version,cost_set.experiment_config_sha256,
               member.invocation_id,member.invocation_version,member.intent_sha256)
          AND r.cost_knowledge_commit_ordinal<=boundary.cost_knowledge_commit_ordinal
          AND NOT EXISTS (
              SELECT 1 FROM dayu_platform.model_invocation_cost_resolutions newer
              WHERE (newer.tenant_id,newer.invocation_id,newer.invocation_version,newer.intent_sha256)=
                    (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
                AND newer.cost_knowledge_commit_ordinal<=boundary.cost_knowledge_commit_ordinal
                AND (newer.cost_resolution_version>r.cost_resolution_version
                     OR newer.cost_knowledge_commit_ordinal>r.cost_knowledge_commit_ordinal));
        IF resolution.currency IS DISTINCT FROM cost_set.cost_base_currency THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COST_SET_BASE_CURRENCY_MISMATCH';
        END IF;
        total:=total+resolution.effective_charge_minor;

        SELECT a.allocation_set_id,a.allocation_set_version,a.allocation_sha256,a.expected_entry_count
        INTO STRICT allocation FROM dayu_platform.experiment_cost_allocation_sets a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
               a.invocation_id,a.invocation_version,a.intent_sha256,
               a.cost_resolution_id,a.cost_resolution_version,a.cost_resolution_sha256)=
              (resolution.tenant_id,resolution.experiment_id,resolution.experiment_version,resolution.experiment_config_sha256,
               resolution.invocation_id,resolution.invocation_version,resolution.intent_sha256,
               resolution.cost_resolution_id,resolution.cost_resolution_version,resolution.cost_resolution_sha256)
          AND (a.cost_allocation_policy_version,a.cost_allocation_policy_sha256,a.cost_recipient_manifest_sha256,
               a.shared_pool_recipient_id,a.shared_pool_recipient_sha256,a.cost_base_currency)=
              (cost_set.cost_allocation_policy_version,cost_set.cost_allocation_policy_sha256,cost_set.cost_recipient_manifest_sha256,
               cost_set.shared_pool_recipient_id,cost_set.shared_pool_recipient_sha256,cost_set.cost_base_currency)
          AND (a.source_effective_charge_minor,a.source_effective_cost_basis,a.source_billing_status,a.source_adjustment_minor)=
              (resolution.effective_charge_minor,resolution.effective_cost_basis,resolution.billing_status,resolution.adjustment_minor)
          AND a.state='SEALED' AND a.allocation_purpose='ACCOUNTING';
        source_count:=0;
        FOR source IN
            SELECT s.* FROM dayu_platform._read_staged_o23_accounting_v1(resolution) s ORDER BY s.entry_ordinal
        LOOP
            IF (source.allocation_set_id,source.allocation_set_version,source.allocation_sha256,source.entry_ordinal)
               IS DISTINCT FROM (allocation.allocation_set_id,allocation.allocation_set_version,
                                 allocation.allocation_sha256,source_count::integer)
               OR entry_count>=2147483647 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=manifest_error;
            END IF;
            entry:=jsonb_populate_record(NULL::dayu_platform.model_cost_set_entries,
                to_jsonb(cost_set)||to_jsonb(source)||jsonb_build_object(
                    'cost_set_state','SEALED','created_at',boundary.cost_cutoff_at,
                    'cut_cost_knowledge_commit_ordinal',boundary.cost_knowledge_commit_ordinal,
                    'cut_cost_knowledge_manifest_root_sha256',boundary.cost_knowledge_manifest_root_sha256,
                    'cut_cost_knowledge_commit_sha256',boundary.cost_knowledge_commit_sha256,
                    'cost_knowledge_commit_ordinal',resolution.cost_knowledge_commit_ordinal,
                    'cost_knowledge_manifest_root_sha256',resolution.cost_knowledge_manifest_root_sha256,
                    'cost_knowledge_commit_sha256',resolution.cost_knowledge_commit_sha256,
                    'effective_minor',resolution.effective_charge_minor,'effective_cost_basis',resolution.effective_cost_basis,
                    'billing_status',resolution.billing_status,'resolution_delta_minor',resolution.adjustment_minor,
                    'entry_ordinal',entry_count));
            entry_members:=array_append(entry_members,'{"entry_ordinal":'||entry_count::text||',"fields":'
                ||dayu_platform.model_cost_entry_fields_v1(
                    entry.tenant_id,entry.experiment_id,entry.experiment_version,entry.experiment_config_sha256,
                    entry.horizon_id,entry.evaluation_version,entry.cost_cutoff_at,entry.cost_set_id,entry.cost_set_version,
                    entry.cost_set_state,entry.cost_knowledge_cut_id,entry.cost_knowledge_cut_version,entry.cost_knowledge_cut_sha256,
                    entry.cut_cost_knowledge_commit_ordinal,entry.cut_cost_knowledge_manifest_root_sha256,entry.cut_cost_knowledge_commit_sha256,
                    entry.cost_allocation_policy_version,entry.cost_allocation_policy_sha256,entry.cost_recipient_manifest_sha256,
                    entry.shared_pool_recipient_id,entry.shared_pool_recipient_sha256,entry.invocation_id,entry.invocation_version,
                    entry.intent_sha256,entry.cost_resolution_id,entry.cost_resolution_version,entry.cost_resolution_sha256,
                    entry.cost_knowledge_commit_ordinal,entry.cost_knowledge_manifest_root_sha256,entry.cost_knowledge_commit_sha256,
                    entry.cost_base_currency,entry.allocation_set_id,entry.allocation_set_version,entry.allocation_sha256,
                    entry.recipient_kind,entry.arm_recipient_arm_id,entry.arm_recipient_arm_code,entry.arm_recipient_id,
                    entry.arm_recipient_sha256,entry.arm_weight_ppm,entry.arm_allocated_minor,entry.shared_recipient_id,
                    entry.shared_recipient_sha256,entry.shared_weight_ppm,entry.shared_allocated_minor,entry.effective_minor,
                    entry.effective_cost_basis,entry.billing_status,entry.resolution_delta_minor,entry.entry_ordinal,entry.entry_sha256)
                ||'}');
            entries:=array_append(entries,entry);
            entry_count:=entry_count+1;
            source_count:=source_count+1;
        END LOOP;
        IF source_count IS DISTINCT FROM allocation.expected_entry_count::bigint
           OR source_count IS DISTINCT FROM experiment.positive_cost_weight_recipient_count::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=manifest_error;
        END IF;
    END LOOP;

    cost_set.expected_invocation_count:=population_count::integer;
    cost_set.expected_entry_count:=entry_count::integer;
    cost_set.total_effective_cost_minor:=total::numeric(38,0);
    cost_set.invocation_population_manifest_root_sha256:=encode(sha256(
        convert_to('DAYU_MODEL_COST_INVOCATION_POPULATION_V1','UTF8')||decode('00','hex')||scope_bytes||decode('00','hex')
        ||convert_to('{"declared_count":'||population_count::text||',"members":['||array_to_string(population_members,',')||']}','UTF8')),'hex');
    cost_set.entry_manifest_root_sha256:=encode(sha256(
        convert_to('DAYU_MODEL_COST_ENTRY_MANIFEST_V1','UTF8')||decode('00','hex')||scope_bytes||decode('00','hex')
        ||convert_to('{"declared_count":'||entry_count::text||',"members":['||array_to_string(entry_members,',')||']}','UTF8')),'hex');
    cost_set.cost_set_sha256:=encode(sha256(dayu_platform.model_cost_set_preimage_v1(
        cost_set.tenant_id,cost_set.experiment_id,cost_set.experiment_version,cost_set.experiment_config_sha256,
        cost_set.cost_set_id,cost_set.cost_set_version,cost_set.cost_knowledge_cut_id,cost_set.cost_knowledge_cut_version,
        cost_set.cost_knowledge_commit_ordinal,cost_set.cost_knowledge_manifest_root_sha256,cost_set.cost_knowledge_commit_sha256,
        cost_set.cost_knowledge_cut_sha256,cost_set.horizon_id,cost_set.evaluation_version,cost_set.idempotency_request_id,
        cost_set.request_identity_sha256,cost_set.cost_cutoff_at,cost_set.cost_base_currency,cost_set.cost_allocation_policy_version,
        cost_set.cost_allocation_policy_sha256,cost_set.cost_recipient_manifest_sha256,cost_set.shared_pool_recipient_id,
        cost_set.shared_pool_recipient_sha256,cost_set.expected_invocation_count,cost_set.invocation_population_manifest_root_sha256,
        cost_set.expected_entry_count,cost_set.total_effective_cost_minor,cost_set.entry_manifest_root_sha256)),'hex');
    entries:=ARRAY(
        SELECT jsonb_populate_record(e,jsonb_build_object('cost_set_sha256',cost_set.cost_set_sha256))
        FROM unnest(entries) e ORDER BY e.entry_ordinal);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=manifest_error;
END;
$body$;

ALTER FUNCTION dayu_platform._plan_staged_cost_set_v1(dayu_platform.model_cost_knowledge_cuts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._plan_staged_cost_set_v1(dayu_platform.model_cost_knowledge_cuts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
