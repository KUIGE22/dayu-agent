-- Private O42 BILLING_STATUS projection. No provider I/O, billing decision or Q72 DML.
CREATE FUNCTION dayu_platform._read_brief_billing_items_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha char(64)
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cost dayu_platform.model_cost_sets%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    member record;
    resolution dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    bill dayu_platform.provider_bill_matches%ROWTYPE;
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    scope_wire text;
    population text;
    member_count bigint;
    invalid constant text:='OUTCOME_BRIEF_BILLING_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_BILLING_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND s.snapshot_state='SEALED' AND s.row_version=2 AND s.cost_set_state='SEALED'
      AND isfinite(s.cut_sealed_at) AND isfinite(s.sealed_at) AND s.sealed_at>=s.cut_sealed_at;
    SELECT c.* INTO STRICT cost FROM dayu_platform.model_cost_sets c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.horizon_id,
           c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,common.horizon_id,
          common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version)
      AND c.state='SEALED' AND c.row_version=1 AND c.sealed_at<=common.cut_sealed_at;
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,c.arm_code)
        =(p_tenant,p_snapshot,p_snapshot_version,p_snapshot_sha,'Q0');
    -- Recompute the original full Q70 and Q71 hashes before grouping allocations by invocation.
    PERFORM 1 FROM dayu_platform._portfolio_outcome_arm_cost_v1(common,cut);
    IF EXISTS (
        SELECT 1 FROM dayu_platform.quant_decision_batches b LEFT JOIN dayu_platform.quant_experiment_units u
          USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 decision_batch_id,decision_batch_version,decision_batch_sha256)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
        GROUP BY b.decision_batch_id,b.decision_batch_version,b.input_state,b.eligible_unit_count
        HAVING count(u.unit_id) FILTER (WHERE u.eligibility_result='ELIGIBLE')<>b.eligible_unit_count
            OR (b.input_state<>'FROZEN' AND count(u.unit_id) FILTER (WHERE u.eligibility_result='ELIGIBLE')>0)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    scope_wire:=(SELECT '['||string_agg(format('{"column":"%s","pg_type":"%s","value":%s}',
        field.name,field.kind,field.value),',' ORDER BY field.ordinal)||']' FROM (VALUES
        (1,'tenant_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(cost.tenant_id)),
        (2,'experiment_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(cost.experiment_id)),
        (3,'experiment_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(cost.experiment_version)),
        (4,'experiment_config_sha256','char(64)',dayu_platform.cost_provider_bpchar_value_json_v1(cost.experiment_config_sha256)),
        (5,'cost_set_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(cost.cost_set_id)),
        (6,'cost_set_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(cost.cost_set_version)),
        (7,'horizon_id','varchar(48)',dayu_platform.cost_provider_text_value_json_v1(cost.horizon_id)),
        (8,'evaluation_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(cost.evaluation_version)),
        (9,'cost_cutoff_at','timestamptz',dayu_platform.cost_provider_timestamp_value_json_v1(cost.cost_cutoff_at))
    ) field(ordinal,name,kind,value));
    WITH expected AS (
        SELECT i.invocation_id,i.invocation_version,i.intent_sha256,
            dayu_platform.model_cost_population_unit_fields_v1(u.tenant_id,u.experiment_id,u.experiment_version,
                u.experiment_config_sha256,u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
                u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id) AS unit_fields,
            CASE WHEN i.invocation_id IS NOT NULL THEN dayu_platform.model_cost_population_invocation_fields_v1(
                i.invocation_id,i.invocation_version,i.intent_sha256,i.model_policy_version,
                i.pricing_snapshot_id,i.pricing_snapshot_version,i.pricing_snapshot_sha256,
                i.provider_billing_account_id,i.provider_account_version,i.provider_account_digest,
                i.route_digest,i.logical_model,i.physical_model) END AS invocation_fields
        FROM dayu_platform.quant_experiment_units u
        LEFT JOIN dayu_platform.agent_research_invocations i
          ON (i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,i.decision_batch_id,
              i.decision_batch_version,i.decision_batch_sha256,i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id)
            =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.decision_batch_id,
              u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
         AND i.role='PRIMARY'
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND u.eligibility_result='ELIGIBLE'
    ), ordered AS (
        SELECT e.*,row_number() OVER (ORDER BY convert_to(e.unit_fields,'UTF8'))-1 AS ordinal FROM expected e
    )
    SELECT count(*),coalesce(string_agg(
         '{"invocation_fields":'||e.invocation_fields||',"ordinal":'||e.ordinal||',"unit_fields":'||e.unit_fields||'}',
         ',' ORDER BY e.ordinal),'')
    INTO member_count,population FROM ordered e
    HAVING count(*)=count(e.invocation_fields) AND count(*)=count(DISTINCT e.unit_fields)
        AND count(*)=count(DISTINCT ROW(e.invocation_id,e.invocation_version,e.intent_sha256))
        AND count(*)=(
            SELECT count(*) FROM (SELECT DISTINCT x.invocation_id,x.invocation_version,x.intent_sha256
              FROM dayu_platform.model_cost_set_entries x
              WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version)=(p_tenant,cost.cost_set_id,cost.cost_set_version)
            ) x)
        AND NOT EXISTS (
            SELECT 1 FROM expected t WHERE NOT EXISTS (
              SELECT 1 FROM dayu_platform.model_cost_set_entries x
              WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version,x.invocation_id,x.invocation_version,x.intent_sha256)
                  =(p_tenant,cost.cost_set_id,cost.cost_set_version,t.invocation_id,t.invocation_version,t.intent_sha256)));
    IF member_count IS DISTINCT FROM cost.expected_invocation_count::bigint
       OR encode(sha256(convert_to('DAYU_MODEL_COST_INVOCATION_POPULATION_V1','UTF8')||decode('00','hex')||
            convert_to(scope_wire,'UTF8')||decode('00','hex')||
            convert_to(format('{"declared_count":%s,"members":[%s]}',member_count,population),'UTF8')),'hex')
            IS DISTINCT FROM cost.invocation_population_manifest_root_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR member IN
        SELECT DISTINCT x.invocation_id,x.invocation_version,x.intent_sha256 FROM dayu_platform.model_cost_set_entries x
        WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version)=(p_tenant,cost.cost_set_id,cost.cost_set_version)
        ORDER BY x.invocation_id,x.invocation_version,x.intent_sha256
    LOOP
        SELECT r.* INTO STRICT resolution FROM dayu_platform.model_invocation_cost_resolutions r
        JOIN dayu_platform.cost_resolution_knowledge_commits k ON
            (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.invocation_id,
             r.invocation_version,r.intent_sha256,r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256,
             r.cost_knowledge_commit_ordinal,r.cost_knowledge_manifest_root_sha256,r.cost_knowledge_commit_sha256)
            =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.invocation_id,
              k.invocation_version,k.invocation_intent_sha256,k.cost_resolution_id,k.cost_resolution_version,k.cost_resolution_sha256,
              k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
               r.invocation_id,r.invocation_version,r.intent_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,member.invocation_id,member.invocation_version,member.intent_sha256)
          AND r.cost_knowledge_commit_ordinal<=cost.cost_knowledge_commit_ordinal
        ORDER BY r.cost_knowledge_commit_ordinal DESC LIMIT 1;
        IF resolution.cost_resolution_sha256::text IS DISTINCT FROM
           encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(resolution)),'hex')
           OR EXISTS (
            SELECT 1 FROM dayu_platform.model_cost_set_entries x
            WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version,x.invocation_id,x.invocation_version,x.intent_sha256)
                =(p_tenant,cost.cost_set_id,cost.cost_set_version,member.invocation_id,member.invocation_version,member.intent_sha256)
              AND ROW(x.cost_resolution_id,x.cost_resolution_version,x.cost_resolution_sha256,
                      x.cost_knowledge_commit_ordinal,x.cost_knowledge_manifest_root_sha256,x.cost_knowledge_commit_sha256,
                      x.effective_minor,x.cost_base_currency,x.effective_cost_basis,x.billing_status,x.resolution_delta_minor)
                  IS DISTINCT FROM ROW(resolution.cost_resolution_id,resolution.cost_resolution_version,resolution.cost_resolution_sha256,
                      resolution.cost_knowledge_commit_ordinal,resolution.cost_knowledge_manifest_root_sha256,resolution.cost_knowledge_commit_sha256,
                      resolution.effective_charge_minor,resolution.currency,resolution.effective_cost_basis,resolution.billing_status,
                      resolution.adjustment_minor)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF resolution.effective_cost_basis='NO_SEND' THEN
            IF resolution.billing_status IS DISTINCT FROM 'MATCHED'
               OR num_nonnulls(resolution.billing_source_id,resolution.billing_source_version,
                       resolution.billing_source_sha256,resolution.billing_source_generation,resolution.billing_source_status)<>0
               OR EXISTS (
                   SELECT 1 FROM dayu_platform.model_provider_request_receipts q
                   WHERE (q.tenant_id,q.invocation_id,q.invocation_version,q.intent_sha256,q.host_lifecycle_state)
                       =(p_tenant,member.invocation_id,member.invocation_version,member.intent_sha256,'PROVIDER_IO_ENTERED')
               ) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            CONTINUE;
        END IF;
        SELECT b.* INTO STRICT bill FROM dayu_platform.provider_bill_matches b
        JOIN dayu_platform.model_provider_request_receipts q
          ON (q.tenant_id,q.invocation_id,q.invocation_version,q.intent_sha256,q.request_ordinal,q.lifecycle_ordinal,
              q.host_lifecycle_state,q.provider_operation_identity_sha256,q.receipt_sha256)
             =(b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.request_ordinal,b.request_lifecycle_ordinal,
               b.request_lifecycle_state,b.provider_operation_identity_sha256,b.request_receipt_sha256)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
               b.match_id,b.match_version,b.match_sha256,b.billing_status)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,member.invocation_id,member.invocation_version,
              member.intent_sha256,resolution.billing_source_generation,resolution.billing_source_id,
              resolution.billing_source_version,resolution.billing_source_sha256,resolution.billing_status)
          AND b.billing_status=resolution.billing_source_status AND b.created_at<=resolution.created_at
          AND b.request_lifecycle_state='PROVIDER_IO_ENTERED'
          AND q.provider_operation_identity_state=b.provider_operation_identity_state
          AND q.provider_operation_id IS NOT DISTINCT FROM b.provider_operation_id;
        IF (CASE bill.billing_status
            WHEN 'PENDING' THEN bill.source_kind IN ('PENDING_RECEIPT','POLL_SCHEDULE_RECEIPT')
            WHEN 'UNAVAILABLE' THEN bill.source_kind IN ('NO_BILL_CAPABILITY','UNAVAILABLE_RECEIPT')
            WHEN 'MATCHED' THEN bill.source_kind='BILL_LINE'
            WHEN 'CONFLICT' THEN bill.source_kind='CONFLICT_RECEIPT'
            ELSE false END) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        item:=jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,
            (to_jsonb(common)-'created_at')||jsonb_build_object('source_kind','BILLING_STATUS',
                'bs_invocation_id',bill.invocation_id,'bs_invocation_version',bill.invocation_version,
                'bs_invocation_intent_sha256',bill.intent_sha256,'bs_cost_resolution_id',resolution.cost_resolution_id,
                'bs_cost_resolution_version',resolution.cost_resolution_version,'bs_cost_resolution_sha256',resolution.cost_resolution_sha256,
                'bs_effective_cost_basis',resolution.effective_cost_basis,'bs_billing_status',bill.billing_status,
                'bs_bill_match_generation',bill.bill_match_generation,'bs_match_id',bill.match_id,
                'bs_match_version',bill.match_version,'bs_match_sha256',bill.match_sha256));
        item.source_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_OUTCOME_BRIEF_BILLING_SOURCE_V1',
           jsonb_build_array(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha,
               common.horizon_id,dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
               common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version,
               common.evaluation_policy_sha256,cost.invocation_population_manifest_root_sha256,cost.entry_manifest_root_sha256,
               bill.invocation_id,bill.invocation_version,bill.intent_sha256,resolution.cost_resolution_id,
               resolution.cost_resolution_version,resolution.cost_resolution_sha256,bill.bill_match_generation,
               bill.match_id,bill.match_version,bill.match_sha256,bill.billing_status,resolution.effective_cost_basis));
        RETURN NEXT item;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_billing_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_billing_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,
    dayu_platform.agent_research_invocations,dayu_platform.cost_resolution_knowledge_commits,
    dayu_platform.model_invocation_cost_resolutions,dayu_platform.provider_bill_matches,
    dayu_platform.model_provider_request_receipts TO dayu_platform_function_owner;
