-- O35 reads one sealed CostSet and validates its original full Q71 collection before selecting the arm.
CREATE FUNCTION dayu_platform._portfolio_outcome_arm_cost_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.common_outcome_ledger_cuts
) RETURNS TABLE(invocation_count integer,invocation_root character(64),entry_count integer,
    entry_root character(64),amount_minor numeric,allocation_state text,cost_basis text,bill_state text)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC' SET row_security=on
AS $body$
DECLARE
    c dayu_platform.model_cost_sets%ROWTYPE;
    a dayu_platform.quant_experiment_arms%ROWTYPE;
    scope_wire text;
    set_hash text;
    expected_empty text;
    original_members text;
    arm_members jsonb;
    arm_scope jsonb;
    full_count bigint;
    full_total numeric;
    full_valid boolean;
    applicable_count bigint;
    invalid constant text:='ARM_OUTCOME_APPLICABILITY_INVALID';
BEGIN
    IF ROW(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
           p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
           p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,
           p_common.cost_set_sha256,p_common.evaluation_version)
       IS DISTINCT FROM ROW(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
           p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,
           p_cut.horizon_id,p_cut.cost_cutoff_at,p_cut.cost_set_id,p_cut.cost_set_version,p_cut.cost_set_sha256,p_cut.evaluation_version)
       OR p_common.cost_set_state<>'SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT c FROM dayu_platform.model_cost_sets x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.horizon_id,
           x.evaluation_version,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.horizon_id,p_common.evaluation_version,p_common.cost_cutoff_at,p_common.cost_set_id,
          p_common.cost_set_version,p_common.cost_set_sha256)
      AND x.state='SEALED' AND x.row_version=1 AND x.sealed_at<=p_common.cut_sealed_at;
    SELECT x.* INTO STRICT a FROM dayu_platform.quant_experiment_arms x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,p_cut.arm_id,p_cut.arm_code);

    set_hash:=encode(sha256(dayu_platform.model_cost_set_preimage_v1(
                c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
                c.cost_set_id,c.cost_set_version,c.cost_knowledge_cut_id,c.cost_knowledge_cut_version,
                c.cost_knowledge_commit_ordinal,c.cost_knowledge_manifest_root_sha256,c.cost_knowledge_commit_sha256,c.cost_knowledge_cut_sha256,
                c.horizon_id,c.evaluation_version,c.idempotency_request_id,c.request_identity_sha256,
                c.cost_cutoff_at,c.cost_base_currency,c.cost_allocation_policy_version,c.cost_allocation_policy_sha256,
                c.cost_recipient_manifest_sha256,c.shared_pool_recipient_id,c.shared_pool_recipient_sha256,c.expected_invocation_count,
                c.invocation_population_manifest_root_sha256,c.expected_entry_count,c.total_effective_cost_minor,c.entry_manifest_root_sha256
    )),'hex');
    IF set_hash IS DISTINCT FROM c.cost_set_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Preserve the original model-cost collection's typed field encodings and exact frame.
    scope_wire:=(SELECT '['||string_agg(format('{"column":"%s","pg_type":"%s","value":%s}',
        field.name,field.kind,field.value),',' ORDER BY field.ordinal)||']'
        FROM (VALUES
            (1,'tenant_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(c.tenant_id)),
            (2,'experiment_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(c.experiment_id)),
            (3,'experiment_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(c.experiment_version)),
            (4,'experiment_config_sha256','char(64)',dayu_platform.cost_provider_bpchar_value_json_v1(c.experiment_config_sha256)),
            (5,'cost_set_id','uuid',dayu_platform.cost_provider_uuid_value_json_v1(c.cost_set_id)),
            (6,'cost_set_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(c.cost_set_version)),
            (7,'horizon_id','varchar(48)',dayu_platform.cost_provider_text_value_json_v1(c.horizon_id)),
            (8,'evaluation_version','bigint',dayu_platform.cost_provider_i64_value_json_v1(c.evaluation_version)),
            (9,'cost_cutoff_at','timestamptz',dayu_platform.cost_provider_timestamp_value_json_v1(c.cost_cutoff_at))
        ) field(ordinal,name,kind,value));
    expected_empty:=encode(sha256(convert_to('DAYU_MODEL_COST_INVOCATION_POPULATION_V1','UTF8')||decode('00','hex')||
        convert_to(scope_wire,'UTF8')||decode('00','hex')||convert_to('{"declared_count":0,"members":[]}','UTF8')),'hex');
    IF c.expected_invocation_count=0 AND c.invocation_population_manifest_root_sha256 IS DISTINCT FROM expected_empty THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    WITH retained AS MATERIALIZED (
        SELECT x.*,row_number() OVER(ORDER BY x.entry_ordinal)-1 AS expected_ordinal,
            (x.recipient_kind='ARM' AND (x.arm_recipient_arm_id,x.arm_recipient_arm_code)=(a.arm_id,a.arm_code)) AS own,
            dayu_platform.model_cost_entry_fields_v1(
                x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                x.horizon_id,x.evaluation_version,x.cost_cutoff_at,x.cost_set_id,
                x.cost_set_version,x.cost_set_state,x.cost_knowledge_cut_id,x.cost_knowledge_cut_version,
                x.cost_knowledge_cut_sha256,x.cut_cost_knowledge_commit_ordinal,x.cut_cost_knowledge_manifest_root_sha256,x.cut_cost_knowledge_commit_sha256,
                x.cost_allocation_policy_version,x.cost_allocation_policy_sha256,x.cost_recipient_manifest_sha256,x.shared_pool_recipient_id,
                x.shared_pool_recipient_sha256,x.invocation_id,x.invocation_version,x.intent_sha256,
                x.cost_resolution_id,x.cost_resolution_version,x.cost_resolution_sha256,x.cost_knowledge_commit_ordinal,
                x.cost_knowledge_manifest_root_sha256,x.cost_knowledge_commit_sha256,x.cost_base_currency,x.allocation_set_id,
                x.allocation_set_version,x.allocation_sha256,x.recipient_kind,x.arm_recipient_arm_id,
                x.arm_recipient_arm_code,x.arm_recipient_id,x.arm_recipient_sha256,x.arm_weight_ppm,
                x.arm_allocated_minor,x.shared_recipient_id,x.shared_recipient_sha256,x.shared_weight_ppm,
                x.shared_allocated_minor,x.effective_minor,x.effective_cost_basis,x.billing_status,
                x.resolution_delta_minor,x.entry_ordinal,x.entry_sha256
            ) AS fields
        FROM dayu_platform.model_cost_set_entries x
        WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version)=(c.tenant_id,c.cost_set_id,c.cost_set_version)
    )
    SELECT count(*),coalesce(sum(CASE WHEN e.recipient_kind='ARM' THEN e.arm_allocated_minor ELSE e.shared_allocated_minor END),0),
        coalesce(bool_and(e.entry_ordinal=e.expected_ordinal
          AND ROW(e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.horizon_id,e.evaluation_version,
                  e.cost_cutoff_at,e.cost_set_sha256,e.cost_set_state,e.cost_base_currency)
              IS NOT DISTINCT FROM ROW(c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.horizon_id,
                  c.evaluation_version,c.cost_cutoff_at,c.cost_set_sha256,c.state,c.cost_base_currency)
          AND (NOT e.own OR (e.arm_weight_ppm,e.arm_recipient_sha256,e.arm_recipient_id)
               IS NOT DISTINCT FROM (a.cost_allocation_weight_ppm,a.cost_recipient_sha256,a.arm_id))),true),
        coalesce(string_agg(format('{"entry_ordinal":%s,"fields":%s}',e.entry_ordinal,e.fields),',' ORDER BY e.entry_ordinal),''),
        count(*) FILTER (WHERE e.own),coalesce(sum(e.arm_allocated_minor) FILTER (WHERE e.own),0),
        coalesce(jsonb_agg(e.fields::jsonb ORDER BY e.entry_ordinal) FILTER (WHERE e.own),'[]'::jsonb),
        (array_agg(e.effective_cost_basis::text ORDER BY
            array_position(ARRAY['MAX','ESTIMATE','ACTUAL','NO_SEND'],e.effective_cost_basis::text)) FILTER(WHERE e.own))[1],
        (array_agg(e.billing_status::text ORDER BY
            array_position(ARRAY['CONFLICT','UNAVAILABLE','PENDING','MATCHED'],e.billing_status::text)) FILTER(WHERE e.own))[1]
    INTO full_count,full_total,full_valid,original_members,applicable_count,amount_minor,arm_members,cost_basis,bill_state
    FROM retained e;
    IF full_count IS DISTINCT FROM c.expected_entry_count::bigint OR full_total IS DISTINCT FROM c.total_effective_cost_minor
       OR full_valid IS DISTINCT FROM true OR c.entry_manifest_root_sha256 IS DISTINCT FROM encode(sha256(
          convert_to('DAYU_MODEL_COST_ENTRY_MANIFEST_V1','UTF8')||decode('00','hex')||convert_to(scope_wire,'UTF8')||decode('00','hex')||
          convert_to(format('{"declared_count":%s,"members":[%s]}',full_count,original_members),'UTF8')),'hex')
       OR applicable_count IS DISTINCT FROM (CASE WHEN a.cost_allocation_weight_ppm>0 THEN c.expected_invocation_count::bigint ELSE 0::bigint END) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    arm_scope:=jsonb_build_array(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
        p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256,
        p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,p_cut.horizon_id,
        p_cut.evaluation_version,dayu_platform.knowledge_timestamp_json_v1(p_cut.cost_cutoff_at)::jsonb,
        p_cut.cost_set_id,p_cut.cost_set_version,p_cut.cost_set_sha256);
    invocation_count:=c.expected_invocation_count;
    invocation_root:=c.invocation_population_manifest_root_sha256;
    entry_count:=applicable_count::integer;
    IF entry_count>0 THEN
        allocation_state:='ARM_ALLOCATED';
        entry_root:=dayu_platform._outcome_cut_hash_v1('ARM_COST_ENTRY_MANIFEST_V1',jsonb_build_array(arm_scope,arm_members));
    ELSE
        allocation_state:=CASE WHEN a.cost_allocation_weight_ppm=0 THEN 'ARM_EMPTY_ZERO_WEIGHT'
            ELSE 'ARM_EMPTY_NO_APPLICABLE_INVOCATIONS' END;
        entry_root:=dayu_platform._outcome_cut_hash_v1('ARM_COST_ENTRY_EMPTY_V1',arm_scope);
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._portfolio_outcome_arm_cost_v1(dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._portfolio_outcome_arm_cost_v1(dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.model_cost_sets,dayu_platform.model_cost_set_entries,dayu_platform.quant_experiment_arms
    TO dayu_platform_function_owner;
