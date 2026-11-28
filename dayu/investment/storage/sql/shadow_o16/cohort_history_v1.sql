-- O16 私有冷读。历史投影取已封存的实物与原审核来源，并保留原业务散列域。

-- 沿用原 C13 全集与清单验证，以一致快照替代写路径行锁。
CREATE FUNCTION dayu_shadow_o16._read_history_population_v1(
    p_tenant pg_catalog.uuid, p_experiment pg_catalog.uuid, p_experiment_version pg_catalog.int8,
    p_experiment_sha pg_catalog.bpchar, p_batch pg_catalog.uuid, p_batch_version pg_catalog.int8,
    p_batch_sha pg_catalog.bpchar
)
RETURNS TABLE (
    experiment dayu_platform.quant_experiments,
    batch dayu_platform.quant_decision_batches,
    members dayu_platform.quant_experiment_units[],
    slots dayu_platform.quant_decision_slots[]
)
LANGUAGE plpgsql STABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $population$
DECLARE
    arm_order constant text[]:=ARRAY['Q0','A1','A2'];
    declared_arm_codes text[];
    declared_arm_ids uuid[];
    eligible_count bigint;
    ineligible_count bigint;
    native_slot_count bigint;
    matched_slot_count bigint;
    unit_rows_valid boolean;
    slot_population_invalid boolean;
    unit_manifest jsonb;
    slot_manifest jsonb;
    invalid constant text:='O26_ELIGIBLE_POPULATION_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR p_tenant IS NULL
       OR NULLIF(current_setting('app.tenant_id',true),'') IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O26_ELIGIBLE_POPULATION_REQUIRES_REPEATABLE_READ';
    END IF;

    -- The frozen parent-phase triggers serialize every birth with Q10.
    -- Verify their installed form before using that fence for these reads.
    IF current_setting('session_replication_role')<>'origin' OR 3 IS DISTINCT FROM (
        SELECT count(*)
        FROM (VALUES
            ('dayu_platform.quant_experiment_arms'::regclass,'tr_q011_parent_phase_v1','guard_q011_parent_phase_v1',
             '943a6bfdc10230068388dd983218eb39d2e76bd0ee15c83fe0a7b4eee098bb63'),
            ('dayu_platform.quant_experiment_units'::regclass,'tr_q012_parent_phase_v1','guard_q012_parent_phase_v1',
             '69f6fe8b1931d05e64bb908fb3ca19088bd681211f05817e0a78aa25b4786e58'),
            ('dayu_platform.quant_decision_slots'::regclass,'tr_q014_parent_phase_v1','guard_q014_parent_phase_v1',
             '9f6009ea3a3e974e91f5c6b50fe595fe201d9f8b5b96456db258f8ae71bc135b')
        ) AS expected(relation_oid,trigger_name,routine_name,body_sha256)
        JOIN pg_trigger t ON t.tgrelid=expected.relation_oid AND t.tgname::text=expected.trigger_name
        JOIN pg_proc f ON f.oid=t.tgfoid
        JOIN pg_language l ON l.oid=f.prolang
        WHERE t.tgenabled IN ('O','A') AND t.tgtype=7 AND t.tgnargs=0 AND t.tgqual IS NULL
          AND NOT t.tgisinternal AND t.tgconstraint=0 AND t.tgparentid=0
          AND f.pronamespace='dayu_platform'::regnamespace
          AND f.proname::text=expected.routine_name AND f.pronargs=0 AND f.prokind='f'
          AND f.prorettype='pg_catalog.trigger'::regtype AND NOT f.proretset
          AND l.lanname='plpgsql' AND f.provolatile='v' AND f.proparallel='u' AND NOT f.proisstrict
          AND pg_get_userbyid(f.proowner)=current_user AND f.prosecdef
          AND f.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
          AND encode(sha256(convert_to(f.prosrc,'UTF8')),'hex')=expected.body_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 历史验收使用同一 RR 快照内的完整父项和清单。
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    IF (ROW(experiment.state,batch.input_state,batch.input_row_version,batch.sealed_at,
            batch.execution_state,batch.execution_row_version,batch.execution_closed_at,batch.execution_failure_code)
        IS NOT DISTINCT FROM ROW('RUNNING','INPUT_COMPLETE',1,NULL,'OPEN',0,NULL,NULL)
        OR (experiment.state IN ('RUNNING','FROZEN','EVALUATED')
            AND ((batch.input_state,batch.input_row_version,batch.sealed_at) IS NOT DISTINCT FROM ('INPUT_COMPLETE',1,NULL)
                 OR (batch.input_state,batch.input_row_version)=('FROZEN',2) AND isfinite(batch.sealed_at))
            AND batch.execution_state IN ('ALL_SLOTS_TERMINAL','FAILED_CLOSED')
            AND batch.execution_row_version=1 AND isfinite(batch.execution_closed_at))) IS NOT TRUE
       OR batch.expected_unit_count<=0
       OR batch.expected_unit_count IS DISTINCT FROM batch.eligible_unit_count::bigint+batch.ineligible_unit_count
       OR batch.expected_slot_count IS DISTINCT FROM 3::bigint*batch.eligible_unit_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(ROW(source.*)::dayu_platform.quant_experiment_units
                     ORDER BY source.unit_ordinal,source.unit_id) INTO members
    FROM (
        SELECT u.* FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
               u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha)
        ORDER BY u.unit_ordinal,u.unit_id
    ) source;
    IF cardinality(members) IS DISTINCT FROM batch.expected_unit_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT count(*) FILTER (WHERE m.eligibility_result='ELIGIBLE'),
           count(*) FILTER (WHERE m.eligibility_result='INELIGIBLE'),
           bool_and(
               ROW(m.experiment_id,m.experiment_version,m.experiment_config_sha256,m.decision_batch_sha256,m.horizon_id)
                   IS NOT DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,p_batch_sha,experiment.horizon_id)
               AND ROW(m.policy_snapshot_id,m.policy_snapshot_version,m.policy_snapshot_sha256) IS NOT DISTINCT FROM
                   ROW(experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256)
               AND m.unit_ordinal=m.ordinality-1
               AND ((m.eligibility_result='ELIGIBLE' AND m.ineligible_reason IS NULL)
                    OR (m.eligibility_result='INELIGIBLE' AND m.ineligible_reason IS NOT NULL)) IS TRUE
               AND num_nonnulls(m.eligibility_policy_version,m.eligibility_policy_sha256,m.eligibility_input_sha256,
                               m.eligibility_receipt_id,m.eligibility_receipt_version,m.eligibility_receipt_sha256)=6
           ) AND count(DISTINCT m.security_id)=count(*),
           jsonb_agg(jsonb_build_array(m.unit_ordinal,m.unit_sha256) ORDER BY m.ordinality)
    INTO eligible_count,ineligible_count,unit_rows_valid,unit_manifest
    FROM unnest(members) WITH ORDINALITY m;

    IF unit_rows_valid IS NOT TRUE
       OR ROW(eligible_count,ineligible_count) IS DISTINCT FROM ROW(batch.eligible_unit_count,batch.ineligible_unit_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Read the declared arm identities under the Q10 lock. The Q14 FK
    -- proves an arm exists but does not make the arm code unique within Q11.
    SELECT array_agg(a.arm_code::text ORDER BY array_position(arm_order,a.arm_code::text)),
           array_agg(a.arm_id ORDER BY array_position(arm_order,a.arm_code::text))
    INTO declared_arm_codes,declared_arm_ids
    FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha);
    IF declared_arm_codes IS DISTINCT FROM arm_order THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Join every actual slot to its exact Q12 identity and the declared Q11 arm.
    WITH native_slots AS MATERIALIZED (
        SELECT s.* FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha)
    ), matched_slots AS MATERIALIZED (
        SELECT m.unit_ordinal,ROW(s.*)::dayu_platform.quant_decision_slots AS slot,
               array_position(arm_order,s.arm_code::text) AS arm_ordinal
        FROM native_slots s
        JOIN unnest(members) m USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,
            unit_id,unit_version,unit_sha256,candidate_id,security_id
        )
        WHERE s.arm_id=declared_arm_ids[array_position(arm_order,s.arm_code::text)]
    ), per_unit_roster AS (
        SELECT ms.unit_ordinal,array_agg((ms.slot).arm_code::text ORDER BY ms.arm_ordinal) AS arm_codes
        FROM matched_slots ms GROUP BY ms.unit_ordinal
    )
    SELECT (SELECT count(*) FROM native_slots),count(*),
           EXISTS (
               SELECT 1 FROM unnest(members) m
               LEFT JOIN per_unit_roster r USING (unit_ordinal)
               WHERE r.arm_codes IS DISTINCT FROM CASE WHEN m.eligibility_result='ELIGIBLE' THEN arm_order END
           ),
           jsonb_agg(jsonb_build_array((ms.slot).arm_code,(ms.slot).slot_sha256)
                     ORDER BY ms.unit_ordinal,ms.arm_ordinal),
           coalesce(array_agg(ms.slot ORDER BY ms.unit_ordinal,ms.arm_ordinal),ARRAY[]::dayu_platform.quant_decision_slots[])
    INTO native_slot_count,matched_slot_count,slot_population_invalid,slot_manifest,slots
    FROM matched_slots ms;
    IF native_slot_count IS DISTINCT FROM batch.expected_slot_count
       OR matched_slot_count IS DISTINCT FROM native_slot_count
       OR slot_population_invalid OR cardinality(slots) IS DISTINCT FROM batch.expected_slot_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- These roots use the active staged O11 domain and field projections. A
    -- native original-profile digest cannot be inferred from these projections.
    IF batch.unit_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_STAGED_O11_UNIT_MANIFEST_V1',dayu_platform.encode_pg_retained_json_value_v1(unit_manifest::json,1))
       OR batch.slot_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_STAGED_O11_SLOT_MANIFEST_V1',dayu_platform.encode_pg_retained_json_value_v1(coalesce(slot_manifest,'[]'::jsonb)::json,1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$population$;
ALTER FUNCTION dayu_shadow_o16._read_history_population_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_population_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 复验真实原 W01/QP 发行、单位策略和已经提交的资格清单。
CREATE FUNCTION dayu_shadow_o16._read_history_cohort_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character
) RETURNS TABLE (batch dayu_platform.quant_decision_batches,members dayu_platform.quant_experiment_units[],
    slots dayu_platform.quant_decision_slots[],policy dayu_platform.quant_policy_snapshots,
    policy_artifact json,weight_artifact json,weight_document json,unit_policy_document json,
    normalized_weight_plan_sha256 character)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    population record;
    sealed dayu_o08_policy_source.seal_receipts_v1%ROWTYPE;
    approval dayu_o08_policy_source.approvals_v1%ROWTYPE;
    verified record;
    weights record;
    unit_manifest record;
    policy_scope character(64);
    policy_document json;
    normalized json;
    invalid constant text:='O16_BASELINE_COHORT_INVALID';
BEGIN
    SELECT * INTO STRICT population FROM dayu_shadow_o16._read_history_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    batch:=population.batch;
    members:=population.members;
    slots:=population.slots;
    SELECT r.* INTO STRICT sealed FROM dayu_o08_policy_source.seal_receipts_v1 r
    JOIN dayu_platform.quant_policy_snapshots p USING (
        tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
        =(p_tenant,(population.experiment).policy_snapshot_id,(population.experiment).policy_snapshot_version,
          (population.experiment).policy_snapshot_sha256)
      AND p.state='SEALED' AND r.sealed_policy IS NOT DISTINCT FROM p;
    policy:=sealed.sealed_policy;
    policy_scope:=dayu_platform._staged_o08_policy_scope_v1(p_tenant,policy.policy_snapshot_id,policy.policy_snapshot_version);
    SELECT * INTO STRICT verified FROM dayu_platform._read_staged_o08_policy_source_v1(
        p_tenant,sealed.aggregate_artifact_id,sealed.aggregate_artifact_version,sealed.aggregate_content_sha256,policy_scope);
    IF verified.policy_bytes IS DISTINCT FROM policy.policy_bytes
       OR verified.producer_receipt_sha256 IS DISTINCT FROM sealed.aggregate_receipt_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    policy_artifact:=verified.aggregate_identity;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    SELECT a.* INTO STRICT approval FROM dayu_o08_policy_source.approvals_v1 a
    WHERE (a.tenant_id,a.policy_scope_sha256)=(p_tenant,policy_scope);
    weight_artifact:=policy_document->'strategy_weight_source';
    SELECT * INTO STRICT weights FROM dayu_o08_policy_source._read_inline_v1(
        p_tenant,weight_artifact,approval.direct_sources->0->>'inline_bytes_sha256',
        'investment.strategy-weight-source',approval.approved_at);
    SELECT * INTO STRICT unit_manifest FROM dayu_o08_policy_source._read_inline_v1(
        p_tenant,policy_document->'unit_policy_manifest',approval.direct_sources->1->>'inline_bytes_sha256',
        'investment.execution-unit-policy-manifest',approval.approved_at);
    weight_document:=weights.document;
    unit_policy_document:=unit_manifest.document;
    IF policy_document->>'strategy_profile' IS DISTINCT FROM 'NAV_DECLARED_WEIGHT_PENDING_AWARE_V1'
       OR json_array_length(weight_document->'strategy_weight_plan') IS DISTINCT FROM cardinality(members)
       OR json_array_length(unit_policy_document->'unit_policies') IS DISTINCT FROM cardinality(members)
       OR EXISTS (
           SELECT 1 FROM json_array_elements(weight_document->'strategy_weight_plan') WITH ORDINALITY w
           LEFT JOIN unnest(members) m ON m.security_id=(w.value->>'security_id')::uuid
           CROSS JOIN LATERAL (
               SELECT unit_policy_document->'unit_policies'->((w.ordinality-1)::int) AS unit_policy
           ) AS source
           WHERE m.unit_id IS NULL
              OR ((source.unit_policy->>'security_id')::uuid,(source.unit_policy->>'ordinal')::bigint)
                  IS DISTINCT FROM (m.security_id,w.ordinality-1)
              OR ((source.unit_policy->>'lot_size')::numeric>0) IS NOT TRUE
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT json_agg(json_build_object('security_id',(w.value->>'security_id')::uuid,
           'target_weight_ppm',(w.value->>'target_weight_ppm')::int) ORDER BY w.ordinality)
    INTO normalized FROM json_array_elements(weight_document->'strategy_weight_plan') WITH ORDINALITY w;
    normalized_weight_plan_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1',dayu_platform.encode_pg_retained_json_value_v1(normalized,1));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 按已经提交的资格事实选取 Q06。其余来源、审批和数值核验沿用原 R21。
CREATE FUNCTION dayu_shadow_o16._read_history_r21_marks_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character
) RETURNS TABLE (
    security_id uuid,mark_price_minor numeric,mark_currency char(3),marked_at timestamptz,
    quote_ordinal bigint,raw_bytes bytea,market_artifact json,valuation_snapshot_sha256 character,
    selected_quote json,market_knowledge json,market_source_refs json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    manifest json;
    document json;
    receipt json;
    calendar_document json;
    calendar_day json;
    policy_document json;
    entry json;
    quote json;
    raw json;
    old_security uuid;
    invalid constant text:='O16_R21_VALUATION_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O16_R21_VALUATION_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT v.valuation_snapshot_id,v.valuation_snapshot_version,v.valuation_snapshot_sha256,v.values_bytes,
           v.input_snapshot_id,v.input_snapshot_version,v.input_snapshot_sha256,
           v.market_event_snapshot_id,v.market_event_snapshot_version,v.market_event_snapshot_sha256,
           v.currency,v.valuation_method,v.sealed_at,r.values_sha256,r.market_bytes_sha256,r.source_roster_sha256,
           r.approved_at,d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256,d.timezone_name,p.policy_bytes
      INTO STRICT selected
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_valuation_snapshots v USING
         (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
          input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
          market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.staged_r21_mark_approvals_v1 r USING
         (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
    JOIN dayu_platform.quant_input_snapshots i USING
         (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
          market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d USING (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
    JOIN dayu_platform.quant_market_event_snapshots m USING
         (tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 s
      ON (s.tenant_id,s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
     AND s.sealed_policy IS NOT DISTINCT FROM p
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND (u.eligibility_result='ELIGIBLE'
           OR (u.eligibility_result,u.ineligible_reason)=('INELIGIBLE','REFERENCE_QUOTE_MISSING'))
      AND v.state='SEALED' AND v.row_version=1 AND v.valuation_method='REVIEWED_R21_MARK_V1'
      AND i.state='SEALED' AND d.state='SEALED' AND m.state='SEALED'
      AND GREATEST(i.sealed_at,d.sealed_at,m.sealed_at)<=v.sealed_at AND v.sealed_at<=r.approved_at
      AND (m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256)=(d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256)
      AND p.state='SEALED' AND p.currency=v.currency AND p.sealed_at<=v.sealed_at;

    IF octet_length(selected.values_bytes) NOT BETWEEN 1 AND 65536
       OR encode(sha256(selected.values_bytes),'hex') IS DISTINCT FROM selected.values_sha256::text
       OR selected.valuation_snapshot_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_STAGED_Q06_R21_MARK_V1',dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                p_tenant,selected.valuation_snapshot_id,selected.valuation_snapshot_version,
                selected.input_snapshot_id,selected.input_snapshot_version,selected.input_snapshot_sha256,
                selected.market_event_snapshot_id,selected.market_event_snapshot_version,selected.market_event_snapshot_sha256,
                selected.valuation_method,selected.currency,selected.values_sha256),1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.values_bytes);
    IF manifest::jsonb-ARRAY['market_artifact','marks'] IS DISTINCT FROM
          '{"schema_name":"investment.staged-r21-mark-selection","schema_version":1}'::jsonb
       OR json_typeof(manifest->'marks') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    market_artifact:=manifest->'market_artifact';
    SELECT source.document,source.receipt INTO STRICT document,receipt
    FROM dayu_platform._read_o16_reviewed_market_document_v1(
        p_tenant,market_artifact,selected.market_bytes_sha256,selected.source_roster_sha256,selected.sealed_at) source;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.policy_bytes);
    IF document->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR document->'knowledge'->'calendar'->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR (document->'knowledge')::jsonb IS DISTINCT FROM (policy_document->'knowledge')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT calendar_document
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
      = (p_tenant,(document->'knowledge'->'calendar'->>'artifact_id')::uuid,
         (document->'knowledge'->'calendar'->>'artifact_version')::bigint,
         selected.calendar_snapshot_sha256,document->'knowledge'->'calendar'->>'producer_receipt_sha256')
      AND a.schema_name='investment.shadow-market-calendar' AND a.schema_version=1
      AND a.state='SEALED' AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF calendar_document::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
            'schema','investment.shadow-market-calendar.v1','timezone',selected.timezone_name)
       OR json_typeof(calendar_document->'days') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    valuation_snapshot_sha256:=selected.valuation_snapshot_sha256;
    mark_currency:=selected.currency;
    FOR entry IN SELECT e.value FROM json_array_elements(manifest->'marks') e LOOP
        security_id:=(entry->>'security_id')::uuid;
        quote_ordinal:=(entry->>'quote_ordinal')::bigint;
        SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
        WHERE q.value->>'security_id'=security_id::text AND q.value->>'purpose'='MARK'
          AND (q.value->>'ordinal')::bigint=quote_ordinal;
        marked_at:=(quote->>'event_at')::timestamptz;
        mark_price_minor:=(quote->>'price_minor')::numeric;
        raw:=quote->'source_record'->'raw_record';
        SELECT c.value INTO STRICT calendar_day
        FROM json_array_elements(calendar_document->'days') WITH ORDINALITY c(value,ordinal)
        WHERE c.ordinal-1=(quote->'calendar_session'->>'record_ordinal')::bigint;
        IF (old_security IS NOT NULL AND old_security>=security_id)
           OR entry::jsonb IS DISTINCT FROM jsonb_build_object(
               'security_id',security_id,'quote_ordinal',quote_ordinal,'raw_sha256',raw->>'raw_sha256')
           OR (mark_price_minor>=0 AND mark_price_minor=trunc(mark_price_minor)
               AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb
               AND quote->'quantity_unit'->>'security_id'=security_id::text
               AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
               AND (quote->>'published_at')::timestamptz BETWEEN marked_at AND selected.cutoff_at
               AND (quote->>'published_at')::timestamptz<=(receipt->>'issued_at')::timestamptz
               AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'securities') c
                      WHERE c.value->>'security_id'=security_id::text)
               AND EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') r
                           WHERE marked_at BETWEEN (r.value->>'start')::timestamptz AND (r.value->>'end')::timestamptz)
               AND extract(epoch FROM selected.as_of_at-marked_at)*1000000<=
                    (policy_document->>'mark_max_age_microseconds')::bigint
               AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') r
                      WHERE r.value::jsonb=(quote->'source_record')::jsonb)) IS NOT TRUE
           OR (quote->'calendar_session'->'source')::jsonb IS DISTINCT FROM (document->'knowledge'->'calendar')::jsonb
           OR calendar_day->>'market_date' IS DISTINCT FROM quote->'calendar_session'->>'calendar_session_id'
           OR calendar_day->>'market_date' IS DISTINCT FROM
                to_char(marked_at AT TIME ZONE selected.timezone_name,'YYYY-MM-DD')
           OR (((dayu_platform.knowledge_timestamp_json_v1(marked_at)::jsonb)#>>'{}')::numeric >=
                (calendar_day->>'open_pg_us')::numeric) IS NOT TRUE
           OR (quote->'source_record'->'source_record_schema')::jsonb IS DISTINCT FROM
               '{"schema_name":"investment.staged-r21-mark-record","schema_version":1}'::jsonb
           OR raw->>'kind' IS DISTINCT FROM 'INLINE' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
        IF octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
           OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256'
           OR dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes)::jsonb IS DISTINCT FROM
               jsonb_build_object('security_id',security_id,'currency',mark_currency,'price_minor',mark_price_minor,
                                  'event_at',quote->>'event_at','published_at',quote->>'published_at') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        old_security:=security_id;
        selected_quote:=quote;
        market_knowledge:=document->'knowledge';
        market_source_refs:=receipt->'source_refs';
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN check_violation THEN
    IF SQLERRM<>'O16_R21_MARKET_ARTIFACT_INVALID' THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_r21_marks_v1(uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_r21_marks_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 按已经提交的资格事实选取 Q03。保留原窗口、槽位、覆盖和参考价校验。
CREATE FUNCTION dayu_shadow_o16._read_history_r21_reference_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid
) RETURNS TABLE (
    security_id uuid,reference_price_minor numeric,reference_currency char(3),reference_at timestamptz,
    calendar_session_ordinal integer,raw_bytes bytea,market_artifact json,session_schedule_artifact json,
    data_snapshot_sha256 character,
    selected_quote json,market_knowledge json,market_source_refs json,reference_observation json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    manifest json;
    document json;
    receipt json;
    policy_document json;
    calendar_artifact json;
    native_calendar json;
    schedule json;
    expected_days jsonb;
    calendar_day json;
    open_at timestamptz;
    close_at timestamptz;
    current_date_key date;
    previous_date_key date;
    first_date_key date;
    previous_close_at timestamptz;
    open_count integer:=0;
    found_later_session boolean:=false;
    quote json;
    candidates json[];
    coverage json;
    assertion json;
    covered_record json;
    record_bytes bytea;
    expected_record json;
    absent_branch boolean;
    raw json;
    instrument_artifact json;
    instrument_document json;
    published_at timestamptz;
    window_start timestamptz;
    window_end timestamptz;
    invalid constant text:='O16_R21_REFERENCE_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O16_R21_REFERENCE_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT d.data_snapshot_sha256,d.artifact_id,d.artifact_version,d.artifact_content_sha256,d.manifest_bytes,
           d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256,d.timezone_name,d.sealed_at,
           a.manifest_sha256,a.market_bytes_sha256,a.source_roster_sha256,
           u.security_id,p.currency,p.policy_bytes,s.execution_window_id,
           u.eligibility_result,u.ineligible_reason,u.eligibility_policy_version,u.eligibility_policy_sha256,
           u.eligibility_input_sha256,u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256
    INTO STRICT selected
    FROM dayu_platform.quant_experiment_units u
    LEFT JOIN dayu_platform.quant_decision_slots s ON
        (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
         s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
         s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.decision_slot_id)
        =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
          u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
          u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,p_slot)
    JOIN dayu_platform.quant_input_snapshots i ON
        (i.tenant_id,i.input_snapshot_id,i.input_snapshot_version,i.input_snapshot_sha256,
         i.market_event_snapshot_id,i.market_event_snapshot_version,i.market_event_snapshot_sha256)
        =(u.tenant_id,u.input_snapshot_id,u.input_snapshot_version,u.input_snapshot_sha256,
          u.market_event_snapshot_id,u.market_event_snapshot_version,u.market_event_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d ON
        (d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256)
        =(i.tenant_id,i.data_snapshot_id,i.data_snapshot_version,i.data_snapshot_sha256)
    JOIN dayu_platform.staged_r21_reference_approvals_v1 a ON
        (a.tenant_id,a.data_snapshot_id,a.data_snapshot_version,a.data_snapshot_sha256)
        =(d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 sealed
      ON (sealed.tenant_id,sealed.policy_snapshot_id,sealed.policy_snapshot_version,sealed.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
     AND sealed.sealed_policy IS NOT DISTINCT FROM p
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND (
          (p_slot IS NOT NULL AND s.arm_code IN ('Q0','A1','A2')
           AND u.eligibility_result='ELIGIBLE')
          OR (p_slot IS NULL AND
              (u.eligibility_result,u.ineligible_reason)=('INELIGIBLE','REFERENCE_QUOTE_MISSING')
              AND num_nonnulls(u.eligibility_policy_version,u.eligibility_policy_sha256,u.eligibility_input_sha256,
                               u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256)=6
              AND NOT EXISTS (SELECT 1 FROM dayu_platform.quant_decision_slots other
                  WHERE (other.tenant_id,other.unit_id,other.unit_version,other.unit_sha256)
                       =(u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)))
      )
      AND d.state='SEALED' AND i.state='SEALED' AND p.state='SEALED'
      AND d.sealed_at<=i.sealed_at AND d.sealed_at<=a.approved_at AND p.sealed_at<=i.sealed_at;

    IF octet_length(selected.manifest_bytes) NOT BETWEEN 1 AND 65536
       OR encode(sha256(selected.manifest_bytes),'hex') IS DISTINCT FROM selected.manifest_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    absent_branch:=p_slot IS NULL;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.manifest_bytes);
    IF manifest::jsonb-ARRAY['market_artifact','close_calendar'] IS DISTINCT FROM
        '{"schema_name":"investment.staged-r21-reference-selection","schema_version":1}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    market_artifact:=manifest->'market_artifact';
    session_schedule_artifact:=manifest->'close_calendar';
    IF ROW((market_artifact->>'artifact_id')::uuid,(market_artifact->>'artifact_version')::bigint,
           market_artifact->>'artifact_content_sha256') IS DISTINCT FROM
       ROW(selected.artifact_id,selected.artifact_version,selected.artifact_content_sha256::text) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT source.document,source.receipt INTO STRICT document,receipt
    FROM dayu_platform._read_o16_reviewed_market_document_v1(
        p_tenant,market_artifact,selected.market_bytes_sha256,selected.source_roster_sha256,selected.sealed_at) source;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.policy_bytes);
    calendar_artifact:=document->'knowledge'->'calendar';
    window_start:=(policy_document->'knowledge'->'window'->>'window_start')::timestamptz;
    window_end:=(policy_document->'knowledge'->'window'->>'window_end')::timestamptz;
    IF (document->'knowledge')::jsonb IS DISTINCT FROM (policy_document->'knowledge')::jsonb
       OR (NOT absent_branch AND
           (document->'knowledge'->'window'->>'execution_window_id')::uuid IS DISTINCT FROM selected.execution_window_id)
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR calendar_artifact->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR (selected.cutoff_at<=selected.as_of_at AND selected.as_of_at<=window_start AND window_start<window_end) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 已审核的开闭市日完整投影须与 O08 原生日历匹配。
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT native_calendar
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
       =(p_tenant,(calendar_artifact->>'artifact_id')::uuid,(calendar_artifact->>'artifact_version')::bigint,
         selected.calendar_snapshot_sha256,calendar_artifact->>'producer_receipt_sha256')
      AND a.state='SEALED' AND a.schema_name='investment.shadow-market-calendar' AND a.schema_version=1
      AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF native_calendar::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
            'schema','investment.shadow-market-calendar.v1','timezone',selected.timezone_name)
       OR json_typeof(native_calendar->'days') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(session_schedule_artifact);
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT schedule
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
       =(p_tenant,(session_schedule_artifact->>'artifact_id')::uuid,(session_schedule_artifact->>'artifact_version')::bigint,
         session_schedule_artifact->>'artifact_content_sha256',session_schedule_artifact->>'producer_receipt_schema_name',
         (session_schedule_artifact->>'producer_receipt_schema_version')::integer,
         session_schedule_artifact->>'producer_receipt_sha256')
      AND session_schedule_artifact->>'tenant_id'=p_tenant::text
      AND session_schedule_artifact->>'schema_name'='investment.staged-r21-close-calendar'
      AND session_schedule_artifact->>'schema_version'='1'
      AND a.state='SEALED' AND a.content_mode='INLINE' AND a.media_type='application/json'
      AND a.schema_name='investment.staged-r21-close-calendar' AND a.schema_version=1
      AND a.sealed_at<=selected.sealed_at AND octet_length(a.inline_bytes) BETWEEN 1 AND 131072
      AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text
      AND encode(sha256(a.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text;
    IF schedule::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
           'schema_name','investment.staged-r21-close-calendar','schema_version',1,
           'calendar',calendar_artifact,'timezone_name',selected.timezone_name)
       OR json_typeof(schedule->'days') IS DISTINCT FROM 'array'
       OR json_array_length(schedule->'days') NOT BETWEEN 2 AND 366 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected_days:='[]'::jsonb;
    FOR calendar_day IN SELECT value FROM json_array_elements(schedule->'days') LOOP
        current_date_key:=(calendar_day->>'market_date')::date;
        IF calendar_day->>'market_date' IS DISTINCT FROM to_char(current_date_key,'YYYY-MM-DD')
           OR current_date_key IS NULL OR (previous_date_key IS NOT NULL AND current_date_key<>previous_date_key+1) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        first_date_key:=coalesce(first_date_key,current_date_key);
        previous_date_key:=current_date_key;
        IF calendar_day->>'state'='CLOSED' THEN
            IF calendar_day::jsonb-ARRAY['market_date','state']<>'{}'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            CONTINUE;
        END IF;
        open_at:=(calendar_day->>'open_at')::timestamptz;
        close_at:=(calendar_day->>'close_at')::timestamptz;
        IF (calendar_day->>'state'='OPEN' AND calendar_day::jsonb-ARRAY['market_date','state','open_at','close_at']='{}'::jsonb
            AND isfinite(open_at) AND isfinite(close_at) AND open_at<close_at
            AND (open_at AT TIME ZONE selected.timezone_name)::date=current_date_key
            AND (close_at AT TIME ZONE selected.timezone_name)::date=current_date_key
            AND (previous_close_at IS NULL OR previous_close_at<open_at)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected_days:=expected_days||jsonb_build_array(jsonb_build_object(
            'market_date',calendar_day->>'market_date','open_pg_us',dayu_platform.knowledge_timestamp_json_v1(open_at)::jsonb));
        previous_close_at:=close_at;
        IF close_at<=selected.as_of_at THEN
            reference_at:=close_at;
            calendar_session_ordinal:=open_count;
        ELSE
            found_later_session:=true;
        END IF;
        open_count:=open_count+1;
    END LOOP;
    IF expected_days IS DISTINCT FROM (native_calendar->'days')::jsonb
       OR first_date_key>(selected.as_of_at AT TIME ZONE selected.timezone_name)::date
       OR previous_date_key<(window_end AT TIME ZONE selected.timezone_name)::date
       OR reference_at IS NULL OR NOT found_later_session THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    security_id:=selected.security_id;
    SELECT ARRAY(SELECT q.value FROM json_array_elements(document->'quotes') q
        WHERE q.value->>'security_id'=security_id::text AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
          AND (q.value->>'event_at')::timestamptz=reference_at
          AND (q.value->'calendar_session'->>'record_ordinal')::integer=calendar_session_ordinal) INTO candidates;
    data_snapshot_sha256:=selected.data_snapshot_sha256;
    market_knowledge:=document->'knowledge';
    market_source_refs:=receipt->'source_refs';
    reference_currency:=selected.currency;
    IF absent_branch THEN
        coverage:=document->'coverage';
        assertion:=coverage->'coverage_assertion';
        IF cardinality(candidates)<>0
           OR assertion->>'kind' IS DISTINCT FROM 'INLINE'
           OR json_array_length(coverage->'records') IS DISTINCT FROM json_array_length(document->'quotes')
           OR (SELECT count(*) FROM json_array_elements(coverage->'securities') c
               WHERE c.value->>'security_id'=security_id::text)<>1
           OR NOT EXISTS (SELECT 1 FROM json_array_elements(coverage->'time_ranges') r
                          WHERE (r.value->>'start')::timestamptz<=reference_at
                            AND (r.value->>'end')::timestamptz>=selected.cutoff_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 审核覆盖前像绑定确切证券、目的、完整记录根及本次知识切点。
        record_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(assertion->>'bytes_base64');
        IF (octet_length(record_bytes),encode(sha256(record_bytes),'hex')) IS DISTINCT FROM
                ((assertion->>'byte_length')::bigint,assertion->>'raw_sha256')
           OR dayu_platform.parse_pg_retained_canonical_document_v1(record_bytes)::jsonb IS DISTINCT FROM
              jsonb_build_object('schema_name','investment.staged-r21-prior-close-coverage','schema_version',1,
                  'tenant_id',p_tenant,'security_id',security_id,'purpose','OFFICIAL_UNADJUSTED_CLOSE',
                  'reference_at',to_char(reference_at,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                  'knowledge',market_knowledge,'records_count',coverage->'complete_record_count',
                  'records_root_sha256',coverage->'complete_records_root_sha256') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 从完整原记录复核零命中。不能只扫描可被截短的 quotes 投影。
        FOR covered_record IN SELECT value FROM json_array_elements(coverage->'records') LOOP
            SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
            WHERE (q.value->'source_record')::jsonb=covered_record::jsonb;
            raw:=covered_record->'raw_record';
            record_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
            expected_record:=json_build_object('security_id',security_id,'currency',reference_currency,
                'price_minor',(quote->>'price_minor')::numeric,'event_at',quote->>'event_at','published_at',quote->>'published_at');
            IF quote->>'security_id' IS DISTINCT FROM security_id::text
               OR quote->>'purpose' IS DISTINCT FROM 'OFFICIAL_UNADJUSTED_CLOSE'
               OR (quote->>'event_at')::timestamptz=reference_at
               OR ((quote->>'event_at')::timestamptz <= (quote->>'published_at')::timestamptz
                   AND (quote->>'published_at')::timestamptz<=selected.cutoff_at
                   AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb) IS NOT TRUE
               OR (covered_record->'source_record_schema')::jsonb IS DISTINCT FROM
                   '{"schema_name":"investment.staged-r21-reference-record","schema_version":1}'::jsonb
               OR raw->>'kind' IS DISTINCT FROM 'INLINE'
               OR (octet_length(record_bytes),encode(sha256(record_bytes),'hex')) IS DISTINCT FROM
                   ((raw->>'byte_length')::bigint,raw->>'raw_sha256')
               OR dayu_platform.parse_pg_retained_canonical_document_v1(record_bytes)::jsonb IS DISTINCT FROM expected_record::jsonb
               OR 1<>(SELECT count(*) FROM json_array_elements(coverage->'records') c
                      WHERE c.value::jsonb=covered_record::jsonb) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END LOOP;
        reference_observation:=json_build_object('kind','MISSING','security_id',security_id,'purpose','OFFICIAL_UNADJUSTED_CLOSE',
            'market_artifact',market_artifact,'session_schedule_artifact',session_schedule_artifact,
            'reference_at',to_char(reference_at,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
            'coverage_assertion_sha256',assertion->'raw_sha256',
            'ineligible_reason',selected.ineligible_reason,
            'eligibility_receipt_id',selected.eligibility_receipt_id,
            'eligibility_receipt_version',selected.eligibility_receipt_version,
            'eligibility_receipt_sha256',selected.eligibility_receipt_sha256,
            'eligibility_input_sha256',selected.eligibility_input_sha256,
            'eligibility_policy_version',selected.eligibility_policy_version,
            'eligibility_policy_sha256',selected.eligibility_policy_sha256);
        RETURN NEXT;
        RETURN;
    END IF;
    IF cardinality(candidates)<>1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    quote:=candidates[1];
    reference_price_minor:=(quote->>'price_minor')::numeric;
    raw:=quote->'source_record'->'raw_record';
    published_at:=(quote->>'published_at')::timestamptz;
    IF (reference_price_minor>=0 AND reference_price_minor=trunc(reference_price_minor)
        AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb
        AND quote->'quantity_unit'->>'security_id'=security_id::text
        AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
        AND published_at BETWEEN reference_at AND selected.cutoff_at
        AND published_at<=(receipt->>'issued_at')::timestamptz
        AND extract(epoch FROM selected.as_of_at-reference_at)*1000000<=
             (policy_document->>'reference_max_age_microseconds')::bigint
        AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'securities') c
               WHERE c.value->>'security_id'=security_id::text)
        AND EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') r
                    WHERE reference_at BETWEEN (r.value->>'start')::timestamptz AND (r.value->>'end')::timestamptz)
        AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') r
               WHERE r.value::jsonb=(quote->'source_record')::jsonb)) IS NOT TRUE
       OR (quote->'calendar_session'->'source')::jsonb IS DISTINCT FROM calendar_artifact::jsonb
       OR quote->'calendar_session'->>'calendar_session_id'
           IS DISTINCT FROM to_char(reference_at AT TIME ZONE selected.timezone_name,'YYYY-MM-DD')
       OR (quote->'source_record'->'source_record_schema')::jsonb IS DISTINCT FROM
            '{"schema_name":"investment.staged-r21-reference-record","schema_version":1}'::jsonb
       OR raw->>'kind' IS DISTINCT FROM 'INLINE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 历史报价的证券映射独立于当前执行整手；完整映射来自已审核报价的原来源清单。
    instrument_artifact:=quote->'instrument'->'source';
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT instrument_document
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
       =(p_tenant,(instrument_artifact->>'artifact_id')::uuid,(instrument_artifact->>'artifact_version')::bigint,
         instrument_artifact->>'artifact_content_sha256',instrument_artifact->>'producer_receipt_sha256')
      AND a.state='SEALED' AND a.schema_name='investment.shadow-instrument-map' AND a.schema_version=1
      AND a.content_mode='INLINE' AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF instrument_document->>'mapping_id' IS DISTINCT FROM quote->'instrument'->>'mapping_id'
       OR instrument_document->>'mapping_version' IS DISTINCT FROM quote->'instrument'->>'mapping_version'
       OR 1<>(SELECT count(*) FROM json_array_elements(instrument_document->'records') e
              WHERE e.value->>'security_id'=security_id::text
                AND e.value->>'ordinal'=quote->'instrument'->>'record_ordinal') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
    IF octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
       OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256'
       OR dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes)::jsonb IS DISTINCT FROM
         jsonb_build_object('security_id',security_id,'currency',reference_currency,'price_minor',reference_price_minor,
                            'event_at',quote->>'event_at','published_at',quote->>'published_at') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    selected_quote:=quote;
    reference_observation:=json_build_object('kind','VALUE','value',reference_price_minor);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN check_violation THEN
    IF SQLERRM<>'O16_R21_MARKET_ARTIFACT_INVALID' THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_r21_reference_v1(uuid,uuid,bigint,character,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_r21_reference_v1(uuid,uuid,bigint,character,uuid)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 按原原语拼装经过审核的市场及 Q03–Q08 单位来源。
CREATE FUNCTION dayu_shadow_o16._read_history_unit_market_v1(
    p_unit dayu_platform.quant_experiment_units,p_slot uuid
) RETURNS TABLE (reference_observation json,mark_selection json,reference_selection json,knowledge json,
    mark_price_minor numeric,reference_price_minor numeric,historical_instrument json,
    market_sources json[],session_schedule_artifact json,
    input_snapshot_sources json,unit_source_evidence json,unit_population json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    ref record;
    mark record;
    evidence record;
    invalid constant text:='O16_UNIT_MARKET_EVIDENCE_INVALID';
BEGIN
    SELECT * INTO STRICT ref FROM dayu_shadow_o16._read_history_r21_reference_v1(
        p_unit.tenant_id,p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,p_slot);
    SELECT * INTO STRICT mark FROM dayu_shadow_o16._read_history_r21_marks_v1(
        p_unit.tenant_id,p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256);
    historical_instrument:=mark.selected_quote->'instrument';
    IF mark.security_id IS DISTINCT FROM p_unit.security_id OR ref.security_id IS DISTINCT FROM p_unit.security_id
       OR mark.market_knowledge::jsonb IS DISTINCT FROM ref.market_knowledge::jsonb
       OR (p_slot IS NOT NULL AND (ref.selected_quote->'instrument')::jsonb IS DISTINCT FROM historical_instrument::jsonb)
       OR ref.reference_observation->>'kind' IS DISTINCT FROM (CASE WHEN p_slot IS NULL THEN 'MISSING' ELSE 'VALUE' END) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT evidence FROM dayu_platform._read_staged_o16_unit_sources_v1(p_unit,
        ref.market_artifact,ref.data_snapshot_sha256,mark.market_artifact,mark.valuation_snapshot_sha256,ref.market_knowledge);
    reference_observation:=ref.reference_observation;
    mark_selection:=json_build_object('source',mark.market_artifact,'record_ordinal',mark.quote_ordinal,
        'purpose','MARK','security_id',p_unit.security_id);
    PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(mark_selection);
    IF p_slot IS NOT NULL THEN
        reference_selection:=json_build_object('source',ref.market_artifact,'record_ordinal',ref.selected_quote->'ordinal',
            'purpose','OFFICIAL_UNADJUSTED_CLOSE','security_id',p_unit.security_id);
        PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(reference_selection);
    END IF;
    knowledge:=ref.market_knowledge;
    mark_price_minor:=mark.mark_price_minor;
    reference_price_minor:=ref.reference_price_minor;
    market_sources:=ARRAY[
        dayu_platform.binding_pg_retained_source_v1(mark.market_artifact,'MARKET_PRICE',0),
        dayu_platform.binding_pg_retained_source_v1(ref.market_artifact,'MARKET_PRICE',1)]
        ||ARRAY(SELECT value FROM json_array_elements(mark.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY(SELECT value FROM json_array_elements(ref.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality);
    session_schedule_artifact:=ref.session_schedule_artifact;
    input_snapshot_sources:=evidence.input_snapshot_sources;
    unit_source_evidence:=evidence.unit_source_evidence;
    unit_population:=evidence.unit_population;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_unit_market_v1(dayu_platform.quant_experiment_units,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_unit_market_v1(dayu_platform.quant_experiment_units,uuid)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 历史物理行解码后用原编码器逐字节往返，拒绝错误类型、顺序与列集合。
CREATE FUNCTION dayu_shadow_o16._decode_history_row_v1(p_table integer,p_row json)
RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $body$
DECLARE
    layout text[]:=dayu_platform._o16_opening_row_layout_v1(p_table);
    field text[];
    position integer:=0;
    column_value json;
    scalar json;
    native jsonb:='{}';
    verified json;
BEGIN
    PERFORM dayu_platform._rr_t_physicalrowv1_9ce56353(p_row);
    FOREACH field SLICE 1 IN ARRAY layout LOOP
        column_value:=p_row->'columns'->position;
        IF column_value->>'column_name' IS DISTINCT FROM field[1]
           OR (column_value->>'ordinal')::integer IS DISTINCT FROM position THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
        END IF;
        scalar:=CASE column_value->'value'->>'kind'
            WHEN 'NULL' THEN 'null'::json
            WHEN 'TEXT_UTF8' THEN to_json(convert_from(dayu_platform.decode_pg_retained_canonical_base64_v1(
                column_value->'value'->>'utf8_base64'),'UTF8'))
            WHEN 'NUMERIC38_12' THEN
                to_json(((column_value->'value'->>'unscaled')::numeric*0.000000000001)::numeric(38,12))
            ELSE column_value->'value'->'value' END;
        native:=native||jsonb_build_object(field[1],scalar);
        position:=position+1;
    END LOOP;
    verified:=CASE p_table
        WHEN 10 THEN to_json(jsonb_populate_record(NULL::dayu_platform.quant_experiments,native))
        WHEN 11 THEN to_json(jsonb_populate_record(NULL::dayu_platform.quant_experiment_arms,native))
        WHEN 12 THEN to_json(jsonb_populate_record(NULL::dayu_platform.quant_experiment_units,native))
        WHEN 13 THEN to_json(jsonb_populate_record(NULL::dayu_platform.quant_decision_batches,native))
        WHEN 15 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_portfolios,native))
        WHEN 16 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_cash_accounts,native))
        WHEN 17 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_position_lots,native))
        WHEN 19 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_ledger_transactions,native))
        WHEN 20 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,native))
        WHEN 74 THEN to_json(jsonb_populate_record(NULL::dayu_platform.shadow_projection_receipts,native))
        END;
    IF verified IS NULL OR p_row::jsonb IS DISTINCT FROM
        dayu_platform._encode_o16_opening_physical_row_v1(p_table,verified)::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    RETURN verified;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._decode_history_row_v1(integer,json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._decode_history_row_v1(integer,json)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_o16._decode_history_rowset_v1(p_table integer,p_rowset json)
RETURNS SETOF json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    rows json[];
BEGIN
    rows:=ARRAY(SELECT value FROM json_array_elements(p_rowset->'rows') WITH ORDINALITY ORDER BY ordinality);
    IF p_rowset::jsonb IS DISTINCT FROM dayu_platform._o16_opening_rowset_v1(p_table,rows)::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    RETURN QUERY SELECT dayu_shadow_o16._decode_history_row_v1(p_table,row_value)
    FROM unnest(rows) WITH ORDINALITY AS native(row_value,position) ORDER BY position;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._decode_history_rowset_v1(integer,json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._decode_history_rowset_v1(integer,json)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 按原 Q44、Q19 和 Q20 校验保留的开仓前缀，无需查询目前余额、持仓和经济头。
CREATE FUNCTION dayu_shadow_o16._read_history_opening_prefix_v1(
    p_tenant pg_catalog.uuid, p_experiment pg_catalog.uuid, p_experiment_version pg_catalog.int8,
    p_experiment_sha pg_catalog.bpchar, p_arm pg_catalog.uuid, p_arm_code pg_catalog.varchar,
    p_portfolio pg_catalog.uuid, p_portfolio_version pg_catalog.int8, p_portfolio_sha pg_catalog.bpchar,p_capture json
)
RETURNS TABLE (
    portfolio dayu_platform.shadow_portfolios,
    cash dayu_platform.shadow_cash_accounts,
    lots dayu_platform.shadow_position_lots[],
    genesis dayu_platform.shadow_projection_receipts,
    opening dayu_platform.shadow_projection_receipts,
    transactions dayu_platform.shadow_ledger_transactions[],
    postings dayu_platform.shadow_ledger_postings[],
    as_of_at pg_catalog.timestamptz
)
LANGUAGE plpgsql STABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $opening$
DECLARE
    captured_receipts dayu_platform.shadow_projection_receipts[];
    captured_postings dayu_platform.shadow_ledger_postings[];
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    tx_postings dayu_platform.shadow_ledger_postings[];
    previous_lot_id uuid;
    seen_lot_ids uuid[]:=ARRAY[]::uuid[];
    tx_role text;
    ordinal integer:=0;
    scope_value json;
    scope_bytes bytea;
    genesis_seed bytea;
    opening_seed bytea;
    commit_seed bytea;
    invalid constant text:='O26_ELIGIBLE_OPENING_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR p_tenant IS NULL
       OR NULLIF(current_setting('app.tenant_id',true),'') IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O26_ELIGIBLE_OPENING_REQUIRES_REPEATABLE_READ';
    END IF;
    IF (p_arm_code IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    portfolio:=json_populate_record(NULL::dayu_platform.shadow_portfolios,
        dayu_shadow_o16._decode_history_row_v1(15,p_capture->'economic_head'));
    IF ROW(portfolio.tenant_id,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
           portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256)
       IS DISTINCT FROM ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
           p_portfolio,p_portfolio_version,p_portfolio_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF portfolio.state IS DISTINCT FROM 'OPEN' OR portfolio.head_economic_commit_ordinal IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT native.* INTO STRICT cash
    FROM dayu_shadow_o16._decode_history_rowset_v1(16,p_capture->'cash_accounts') decoded(row_value)
    CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_cash_accounts,decoded.row_value) native;
    IF ROW(cash.tenant_id,cash.portfolio_id,cash.portfolio_version)
        IS DISTINCT FROM ROW(p_tenant,p_portfolio,p_portfolio_version) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF ROW(cash.experiment_id,cash.experiment_version,cash.experiment_config_sha256,
           cash.arm_id,cash.arm_code,cash.portfolio_sha256,cash.currency,
           cash.creation_origin,cash.row_version,cash.ledger_cursor,cash.reserved_minor)
        IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
           p_arm,p_arm_code,p_portfolio_sha,portfolio.base_currency,'OPENING',0,0,0) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    lots:=ARRAY[]::dayu_platform.shadow_position_lots[];
    FOR lot IN
        SELECT native.*
        FROM dayu_shadow_o16._decode_history_rowset_v1(17,p_capture->'position_lots') decoded(row_value)
        CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_position_lots,decoded.row_value) native
    LOOP
        IF ROW(lot.tenant_id,lot.portfolio_id,lot.portfolio_version)
               IS DISTINCT FROM ROW(p_tenant,p_portfolio,p_portfolio_version)
           OR (previous_lot_id IS NOT NULL AND lot.lot_id<=previous_lot_id)
           OR ROW(lot.experiment_id,lot.experiment_version,lot.experiment_config_sha256,
               lot.arm_id,lot.arm_code,lot.portfolio_sha256,lot.currency,
               lot.creation_origin,lot.row_version,lot.settled_quantity,lot.reserved_quantity)
            IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
               p_arm,p_arm_code,p_portfolio_sha,cash.currency,'OPENING',0,lot.quantity,0) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        lots:=array_append(lots,lot);
        previous_lot_id:=lot.lot_id;
    END LOOP;

    captured_receipts:=ARRAY(
        SELECT native FROM dayu_shadow_o16._decode_history_rowset_v1(74,p_capture->'projection_receipts') decoded(row_value)
        CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_projection_receipts,decoded.row_value) native);
    IF (SELECT count(*) FROM unnest(captured_receipts) r WHERE r.subject_kind='ECONOMIC_COMMIT')<>2
       OR EXISTS (
           SELECT 1 FROM unnest(captured_receipts) WITH ORDINALITY r
           WHERE ROW(r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
                  r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
               IS DISTINCT FROM ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
                   p_portfolio,p_portfolio_version,p_portfolio_sha)
             OR ROW(r.projection_receipt_id,r.projection_receipt_version) <= ROW(
                 (captured_receipts[(r.ordinality-1)::integer]).projection_receipt_id,
                 (captured_receipts[(r.ordinality-1)::integer]).projection_receipt_version)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO STRICT opening FROM unnest(captured_receipts) r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
           r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
          p_portfolio,p_portfolio_version,p_portfolio_sha,portfolio.head_economic_commit_ordinal,
          portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
      AND r.subject_kind='ECONOMIC_COMMIT' AND r.economic_operation_kind='OPENING';
    SELECT r.* INTO STRICT genesis FROM unnest(captured_receipts) r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
           r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
          p_portfolio,p_portfolio_version,p_portfolio_sha,opening.prior_commit_ordinal,
          opening.prior_manifest_root_sha256,opening.prior_commit_sha256)
      AND r.subject_kind='ECONOMIC_COMMIT' AND r.economic_operation_kind='ECONOMIC_GENESIS'
      AND r.authority_commit_ordinal=0;

    -- 使用捕获的两个原 Q74 计算完整开仓权威。
    scope_value:=json_build_object(
        'tenant_id',portfolio.tenant_id,'experiment_id',portfolio.experiment_id,
        'experiment_version',portfolio.experiment_version,'experiment_config_sha256',portfolio.experiment_config_sha256,
        'arm_id',portfolio.arm_id,'arm_code',portfolio.arm_code,'portfolio_id',portfolio.portfolio_id,
        'portfolio_version',portfolio.portfolio_version,'portfolio_sha256',portfolio.portfolio_sha256);
    scope_bytes:=dayu_platform.encode_pg_retained_json_value_v1(scope_value,1);
    genesis_seed:=scope_bytes||convert_to(':ECONOMIC_GENESIS','UTF8');
    opening_seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        scope_value,opening.prior_commit_ordinal,opening.prior_manifest_root_sha256,
        opening.prior_commit_sha256,opening.economic_operation_key_sha256,opening.economic_operation_kind,
        opening.economic_business_manifest_sha256,dayu_platform.knowledge_timestamp_json_v1(opening.created_at)::json),1);
    commit_seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        scope_value,opening.economic_commit_ordinal,opening.economic_manifest_root_sha256,
        opening.economic_operation_key_sha256,opening.economic_operation_kind,opening.economic_business_manifest_sha256),1);
    IF num_nonnulls(genesis.prior_commit_ordinal,genesis.prior_manifest_root_sha256,genesis.prior_commit_sha256)<>0
       OR ROW(genesis.economic_commit_ordinal,genesis.economic_manifest_root_sha256,genesis.economic_commit_sha256)
          IS DISTINCT FROM ROW(0,
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',genesis_seed),
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',genesis_seed))
       OR ROW(genesis.economic_commit_ordinal,genesis.economic_manifest_root_sha256,genesis.economic_commit_sha256)
          IS DISTINCT FROM ROW(genesis.authority_commit_ordinal,genesis.authority_manifest_root_sha256,genesis.authority_commit_sha256)
       OR ROW(opening.economic_commit_ordinal,opening.economic_manifest_root_sha256,opening.economic_commit_sha256)
          IS DISTINCT FROM ROW(opening.authority_commit_ordinal,opening.authority_manifest_root_sha256,opening.authority_commit_sha256)
       OR ROW(opening.economic_manifest_root_sha256,opening.economic_commit_sha256)
          IS DISTINCT FROM ROW(
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',opening_seed),
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',commit_seed))
       OR genesis.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
          scope_bytes||convert_to(':'||genesis.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR opening.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
          scope_bytes||convert_to(':'||opening.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR genesis.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(genesis),'UTF8'))
       OR opening.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(opening),'UTF8'))
       OR NOT isfinite(genesis.created_at) OR NOT isfinite(opening.created_at)
       OR NOT isfinite(portfolio.created_at) OR NOT isfinite(cash.created_at)
       OR portfolio.created_at>genesis.created_at OR genesis.created_at>opening.created_at
       OR cash.created_at>opening.created_at
       OR EXISTS (
           SELECT 1 FROM unnest(lots) l
           WHERE NOT isfinite(l.created_at) OR l.created_at>opening.created_at
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 捕获的开仓事务按原 ordinal 排列，每条恰有两个连续分录。
    transactions:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    postings:=ARRAY[]::dayu_platform.shadow_ledger_postings[];
    captured_postings:=ARRAY(
        SELECT native FROM dayu_shadow_o16._decode_history_rowset_v1(20,p_capture->'economic_commits'->1->'postings')
            decoded(row_value)
        CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_ledger_postings,decoded.row_value) native);
    FOR tx IN
        SELECT native.* FROM dayu_shadow_o16._decode_history_rowset_v1(
            19,p_capture->'economic_commits'->1->'transactions') decoded(row_value)
        CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_ledger_transactions,decoded.row_value) native
    LOOP
        IF ROW(tx.tenant_id,tx.portfolio_id,tx.portfolio_version)
           IS DISTINCT FROM ROW(p_tenant,p_portfolio,p_portfolio_version) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF ROW(tx.experiment_id,tx.experiment_version,tx.experiment_config_sha256,
               tx.arm_id,tx.arm_code,tx.portfolio_sha256,tx.currency,tx.transaction_kind,
               tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256,
               tx.economic_transaction_ordinal,tx.created_at)
            IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
               p_arm,p_arm_code,p_portfolio_sha,cash.currency,'OPENING',
               opening.authority_commit_ordinal,opening.authority_manifest_root_sha256,opening.authority_commit_sha256,
               ordinal,opening.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        tx_postings:=captured_postings[(ordinal*2+1):(ordinal*2+2)];
        IF EXISTS (SELECT 1 FROM unnest(tx_postings) p
            WHERE ROW(p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
              IS DISTINCT FROM ROW(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF cardinality(tx_postings) IS DISTINCT FROM 2
           OR ROW((tx_postings[2]).posting_ordinal,(tx_postings[2]).account_kind,
                  (tx_postings[2]).system_account_code,(tx_postings[2]).debit,(tx_postings[2]).credit)
              IS DISTINCT FROM ROW(1,'SYSTEM_EQUITY','OPENING_EQUITY',0,tx.transaction_amount_minor) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        IF ordinal=0 THEN
            IF tx.security_id IS NOT NULL OR tx.transaction_amount_minor IS DISTINCT FROM cash.balance_minor
               OR ROW((tx_postings[1]).posting_ordinal,(tx_postings[1]).account_kind,
                      (tx_postings[1]).cash_account_id,(tx_postings[1]).cash_currency,
                      (tx_postings[1]).debit,(tx_postings[1]).credit)
                  IS DISTINCT FROM ROW(0,'CASH_AVAILABLE',cash.cash_account_id,cash.currency,cash.balance_minor,0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            tx_role:='OPENING_CASH';
        ELSE
            SELECT l.* INTO STRICT lot FROM unnest(lots) l
            WHERE l.lot_id=(tx_postings[1]).position_lot_id;
            IF lot.lot_id=ANY(seen_lot_ids)
               OR ROW(tx.security_id,tx.transaction_amount_minor) IS DISTINCT FROM ROW(lot.security_id,lot.quantity)
               OR ROW((tx_postings[1]).posting_ordinal,(tx_postings[1]).account_kind,
                      (tx_postings[1]).position_security_id,(tx_postings[1]).position_lot_creation_sha256,
                      (tx_postings[1]).debit,(tx_postings[1]).credit)
                  IS DISTINCT FROM ROW(0,'POSITION_AVAILABLE',lot.security_id,lot.lot_creation_sha256,lot.quantity,0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            seen_lot_ids:=array_append(seen_lot_ids,lot.lot_id);
            tx_role:='OPENING_POSITION';
        END IF;
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(tx,'OPENING',tx_role,tx_postings);
        transactions:=array_append(transactions,tx);
        postings:=array_cat(postings,tx_postings);
        ordinal:=ordinal+1;
    END LOOP;
    IF ordinal IS DISTINCT FROM 1+cardinality(lots)
       OR cardinality(captured_postings) IS DISTINCT FROM 2*ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    as_of_at:=opening.created_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$opening$;
ALTER FUNCTION dayu_shadow_o16._read_history_opening_prefix_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_opening_prefix_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,json)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 沿用 G02 原资金和开仓绑定、实物顺序、账本及现金/批次数值配对。
CREATE FUNCTION dayu_shadow_o16._read_history_opening_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_arm_id uuid,p_arm_code varchar,p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character,
    p_policy dayu_platform.quant_policy_snapshots,p_capture json
) RETURNS TABLE (settlement_cash_account_id uuid,funding_ordinal bigint,funding_artifact json,
    opening_artifact json,opening_manifest_sha256 character,opening_commit_sha256 character,
    funding_bytes bytea,opening_bytes bytea,portfolio dayu_platform.shadow_portfolios,
    cash dayu_platform.shadow_cash_accounts,position_lots dayu_platform.shadow_position_lots[],
    genesis_commit dayu_platform.shadow_projection_receipts,opening_commit dayu_platform.shadow_projection_receipts,
    transactions dayu_platform.shadow_ledger_transactions[],postings dayu_platform.shadow_ledger_postings[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    native_opening record;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    fund record;
    opened record;
    portfolio_scope json;
    scope_sha character(64);
    funding_sha character(64);
    roster json[];
    policy_document json;
    entry json;
    facts json;
    cash_entry json;
    invalid constant text:='O16_OPENING_SETTLEMENT_SOURCE_INVALID';
BEGIN
    -- 在保留介质中重证开仓，再读取原不可变 G02 工件。
    SELECT * INTO STRICT native_opening FROM dayu_shadow_o16._read_history_opening_prefix_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm_id,p_arm_code,p_portfolio,p_portfolio_version,p_portfolio_sha,p_capture);
    portfolio:=native_opening.portfolio;
    cash:=native_opening.cash;
    IF (p_policy.tenant_id,p_policy.state,p_policy.currency) IS DISTINCT FROM (p_tenant,'SEALED',portfolio.base_currency)
       OR (p_policy.sealed_at<=native_opening.as_of_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    portfolio_scope:=json_build_object('tenant_id',p_tenant,'experiment_id',portfolio.experiment_id,
        'experiment_version',portfolio.experiment_version,'experiment_config_sha256',portfolio.experiment_config_sha256,
        'arm_id',portfolio.arm_id,'arm_code',portfolio.arm_code,'portfolio_id',p_portfolio,'portfolio_version',p_portfolio_version);
    scope_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_OPENING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(portfolio_scope,1));
    funding_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_FUNDING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant),1));
    SELECT * INTO STRICT fund FROM dayu_platform._read_o16_opening_artifact_v1(
        p_tenant,portfolio.funding_artifact_id,portfolio.funding_artifact_version,portfolio.funding_artifact_content_sha256,
        'investment.shadow-funding-snapshot',funding_sha,portfolio.created_at);
    SELECT * INTO STRICT opened FROM dayu_platform._read_o16_opening_artifact_v1(
        p_tenant,portfolio.opening_artifact_id,portfolio.opening_artifact_version,portfolio.opening_artifact_content_sha256,
        'investment.shadow-opening-manifest',scope_sha,portfolio.created_at);
    -- 保持原 G02 两种载体、双人口根与每一条资金原序的方程。
    PERFORM dayu_platform._rr_g02_check_opening_funding_v1(opened.document,fund.document);
    roster:=dayu_platform.sources_pg_retained_shadow_opening_manifest_v1(opened.document,opened.identity,opened.receipt);
    IF (opened.document->'scope')::jsonb IS DISTINCT FROM portfolio_scope::jsonb
       OR (opened.document->'funding')::jsonb IS DISTINCT FROM fund.identity::jsonb
       OR (opened.receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(roster)
       OR (fund.receipt->'source_refs')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            fund.identity,fund.document,'INLINE',NULL,ARRAY[]::json[])
            IS DISTINCT FROM portfolio.funding_artifact_content_sha256::text
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            opened.identity,opened.document,'INLINE',NULL,roster)
            IS DISTINCT FROM portfolio.opening_artifact_content_sha256::text
       OR dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_OPENING_MANIFEST_V1',opened.raw_bytes)
            IS DISTINCT FROM portfolio.opening_manifest_sha256
       OR json_array_length(opened.document->'cash_lines') IS DISTINCT FROM 1
       OR json_array_length(opened.document->'lot_lines') IS DISTINCT FROM cardinality(native_opening.lots) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(p_policy.policy_bytes);
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(policy_document->'settlement_funding_cash_ordinal');
    funding_ordinal:=(policy_document->>'settlement_funding_cash_ordinal')::bigint;
    SELECT e.value INTO STRICT cash_entry FROM json_array_elements(opened.document->'cash_lines') e
    WHERE (e.value->>'funding_ordinal')::bigint=funding_ordinal;
    facts:=dayu_platform._rr_g02_opening_cash_facts_v1(cash_entry->'creation_facts');
    tx:=native_opening.transactions[1];
    IF ROW((cash_entry->>'account_id')::uuid,cash_entry->'currency_unit'->>'currency',
           (cash_entry->>'balance_minor')::numeric,(cash_entry->>'reserved_minor')::numeric)
       IS DISTINCT FROM ROW(cash.cash_account_id,cash.currency::text,cash.balance_minor,cash.reserved_minor)
       OR ROW((facts->'transaction_plan'->>'ledger_transaction_id')::uuid,
              (facts->'transaction_plan'->>'transaction_version')::bigint)
            IS DISTINCT FROM ROW(tx.ledger_transaction_id,tx.transaction_version)
       OR facts->>'created_at_native' IS DISTINCT FROM (dayu_platform.fee_timestamp_json_v1(portfolio.created_at)::json#>>'{}') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR entry IN SELECT e.value FROM json_array_elements(opened.document->'lot_lines') e LOOP
        SELECT l.* INTO STRICT lot FROM unnest(native_opening.lots) l WHERE l.lot_id=(entry->>'lot_id')::uuid;
        facts:=dayu_platform._rr_g02_opening_lot_facts_v1(entry->'creation_facts');
        SELECT t.* INTO STRICT tx FROM unnest(native_opening.transactions) t
        WHERE (t.ledger_transaction_id,t.transaction_version)
           =((facts->'transaction_plan'->>'ledger_transaction_id')::uuid,
             (facts->'transaction_plan'->>'transaction_version')::bigint);
        IF ROW((entry->>'security_id')::uuid,entry->'currency_unit'->>'currency',(entry->>'acquired_market_date')::date,
               (entry->>'quantity')::numeric,(entry->>'settled_quantity')::numeric,(entry->>'reserved_quantity')::numeric,
               (entry->>'unit_cost_minor')::numeric)
           IS DISTINCT FROM ROW(lot.security_id,lot.currency::text,lot.acquired_market_date,lot.quantity,
                                lot.settled_quantity,lot.reserved_quantity,lot.unit_cost_minor)
           OR facts->>'created_at_native' IS DISTINCT FROM (dayu_platform.fee_timestamp_json_v1(portfolio.created_at)::json#>>'{}')
           OR NOT EXISTS (SELECT 1 FROM unnest(native_opening.postings) p
               WHERE (p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,p.posting_ordinal,p.position_lot_id)
                   =(tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint,0,lot.lot_id)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    settlement_cash_account_id:=cash.cash_account_id;
    funding_artifact:=fund.identity;
    opening_artifact:=opened.identity;
    opening_manifest_sha256:=portfolio.opening_manifest_sha256;
    opening_commit_sha256:=(native_opening.opening).economic_commit_sha256;
    funding_bytes:=fund.raw_bytes;
    opening_bytes:=opened.raw_bytes;
    position_lots:=native_opening.lots;
    genesis_commit:=native_opening.genesis;
    opening_commit:=native_opening.opening;
    transactions:=native_opening.transactions;
    postings:=native_opening.postings;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_opening_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots,json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_opening_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots,json)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 按原 FIFO 从封存的 Q17/Q74 与 Q19/Q20 选取并验证出售批次。
CREATE FUNCTION dayu_shadow_o16._select_history_lot_v1(
    p_opening dayu_platform.shadow_projection_receipts,p_lots dayu_platform.shadow_position_lots[],
    p_transactions dayu_platform.shadow_ledger_transactions[],p_postings dayu_platform.shadow_ledger_postings[],
    p_security uuid,p_lot_size numeric,p_receipts dayu_platform.shadow_projection_receipts[]
) RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO,YMD' AS $body$
DECLARE
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    receipt dayu_platform.shadow_projection_receipts%ROWTYPE;
    transaction_row dayu_platform.shadow_ledger_transactions%ROWTYPE;
    lineage json[];
    invalid constant text:='O16_BASELINE_SELL_LOT_LINEAGE_REQUIRED';
BEGIN
    SELECT l.* INTO lot FROM unnest(p_lots) l
    WHERE l.security_id=p_security AND l.settled_quantity-l.reserved_quantity>=p_lot_size
    ORDER BY l.acquired_market_date,l.lot_id LIMIT 1;
    IF NOT FOUND THEN RETURN json_build_object('kind','ABSENT'); END IF;

    SELECT r.* INTO STRICT receipt FROM unnest(p_receipts) r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
        =(lot.tenant_id,lot.experiment_id,lot.experiment_version,lot.experiment_config_sha256,
          lot.arm_id,lot.arm_code,lot.portfolio_id,lot.portfolio_version,lot.portfolio_sha256)
      AND (r.subject_kind,r.lot_id,r.economic_operation_key_sha256)=('LOT',lot.lot_id,p_opening.economic_operation_key_sha256);
    IF (receipt.lot_security_id,receipt.lot_creation_sha256,receipt.observed_row_version,receipt.observed_projection_sha256,
        receipt.economic_commit_ordinal,receipt.economic_manifest_root_sha256,receipt.economic_commit_sha256,
        receipt.observed_at,receipt.created_at,receipt.projection_receipt_version)
       IS DISTINCT FROM (lot.security_id,lot.lot_creation_sha256,lot.row_version,lot.projection_sha256,
           p_opening.economic_commit_ordinal,p_opening.economic_manifest_root_sha256,p_opening.economic_commit_sha256,
           p_opening.created_at,p_opening.created_at,1)
       OR receipt.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           convert_to(p_opening.economic_operation_key_sha256::text||':LOT:'||lot.lot_id::text||':'||lot.row_version::text,'UTF8'))
       OR receipt.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(receipt),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT t.* INTO STRICT transaction_row FROM unnest(p_transactions) t
    JOIN unnest(p_postings) p USING (tenant_id,ledger_transaction_id,transaction_version)
    WHERE (p.posting_ordinal,p.account_kind,p.position_lot_id,p.position_security_id,p.position_lot_creation_sha256)
        =(0,'POSITION_AVAILABLE',lot.lot_id,lot.security_id,lot.lot_creation_sha256)
      AND (t.transaction_kind,t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
        =('OPENING',p_opening.economic_commit_ordinal,p_opening.economic_manifest_root_sha256,p_opening.economic_commit_sha256);
    lineage:=ARRAY[dayu_platform._encode_o16_opening_physical_row_v1(19,to_json(transaction_row))]
        ||ARRAY(SELECT dayu_platform._encode_o16_opening_physical_row_v1(20,to_json(p)) FROM unnest(p_postings) p
                 WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version)
                    =(transaction_row.tenant_id,transaction_row.ledger_transaction_id,transaction_row.transaction_version)
                 ORDER BY p.posting_ordinal);
    IF cardinality(lineage)<>3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN json_build_object('kind','SELECTED','lot',dayu_platform._encode_o16_opening_physical_row_v1(17,to_json(lot)),
        'creation_lineage',to_json(lineage),
        'projection_receipt',dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(receipt)),
        'available_quantity',lot.settled_quantity-lot.reserved_quantity);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._select_history_lot_v1(dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],uuid,numeric,dayu_platform.shadow_projection_receipts[]) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._select_history_lot_v1(dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],uuid,numeric,dayu_platform.shadow_projection_receipts[])
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 两种原 Q02 共享封存形状。发行前像从已经验证的原父项推导。
CREATE FUNCTION dayu_shadow_o16._read_history_q02_v1(
    p_tenant uuid,p_artifact uuid,p_expected_execution json,p_is_capture boolean
) RETURNS TABLE (artifact dayu_platform.quant_artifacts,identity json,document json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    expected_schema text:=CASE WHEN p_is_capture THEN 'investment.own-economic-capture' ELSE 'investment.baseline-input-snapshot' END;
    route text:=CASE WHEN p_is_capture THEN 'investment.staged-o16-capture' ELSE 'investment.staged-o16-baseline' END;
    issuance_domain text:=CASE WHEN p_is_capture THEN 'DAYU_STAGED_O16_CAPTURE_ISSUANCE_V1' ELSE 'DAYU_STAGED_O16_BASELINE_ISSUANCE_V1' END;
    producer_domain text:=CASE WHEN p_is_capture THEN 'O16_CAPTURE_PRODUCER_V1:' ELSE 'O16_BASELINE_PRODUCER_V1:' END;
    execution_bytes bytea:=dayu_platform.encode_pg_retained_json_value_v1(p_expected_execution,1);
    receipt json;
    sources json[];
BEGIN
    SELECT q.* INTO STRICT artifact FROM dayu_platform.quant_artifacts q
    WHERE (q.tenant_id,q.artifact_id,q.artifact_version)=(p_tenant,p_artifact,1);
    IF ROW(artifact.schema_name,artifact.schema_version,artifact.state,artifact.row_version,artifact.media_type,
           artifact.content_mode,artifact.producer_receipt_schema_name,artifact.producer_receipt_schema_version)
       IS DISTINCT FROM ROW(expected_schema,1,'SEALED',2,'application/json','INLINE','investment.artifact-producer-receipt',1)
       OR artifact.resource_reference_bytes IS NOT NULL OR artifact.inline_bytes IS NULL
       OR artifact.producer_receipt_bytes IS NULL OR isfinite(artifact.created_at) IS NOT TRUE
       OR artifact.sealed_at IS DISTINCT FROM artifact.created_at OR artifact.created_at>transaction_timestamp()
       OR encode(sha256(artifact.producer_receipt_bytes),'hex') IS DISTINCT FROM artifact.producer_receipt_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    identity:=json_build_object('tenant_id',p_tenant,'artifact_id',artifact.artifact_id,'artifact_version',1,
        'artifact_content_sha256',artifact.artifact_content_sha256,'schema_name',artifact.schema_name,'schema_version',1,
        'state','SEALED','producer_receipt_schema_name',artifact.producer_receipt_schema_name,'producer_receipt_schema_version',1,
        'producer_receipt_sha256',artifact.producer_receipt_sha256);
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(artifact.inline_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',identity,'producer_receipt_bytes_hex',encode(artifact.producer_receipt_bytes,'hex'),
        'content_mode','INLINE','media_type','application/json'));
    sources:=ARRAY(SELECT value FROM json_array_elements(document->'sources'->'sources') WITH ORDINALITY ORDER BY ordinality);
    IF (receipt->'producer')::jsonb IS DISTINCT FROM ((document->'header'->'profile')::jsonb||
          jsonb_build_object('producer_id',dayu_platform._economic_uuid_v1_internal(convert_to(producer_domain||p_tenant::text,'UTF8'))))
       OR (receipt->>'issued_at') IS DISTINCT FROM to_char(artifact.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
       OR (receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(sources)
       OR (receipt->'authentication')::jsonb IS DISTINCT FROM jsonb_build_object(
            'kind','INTERNAL_PRODUCER','authority_route',route,'authority_binding_sha256',
            dayu_platform._economic_hash_v1_internal(issuance_domain,execution_bytes),
            'execution_schema_name',route||'-execution','execution_schema_version',1,
            'execution_bytes_base64',replace(encode(execution_bytes,'base64'),chr(10),''))
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,document,'INLINE',NULL,sources)
            IS DISTINCT FROM artifact.artifact_content_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_history_q02_v1(uuid,uuid,json,boolean) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_history_q02_v1(uuid,uuid,json,boolean)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 保留载体只允许开仓前缀加原空行族，并以 G02 与实际不可变父项独立重证。
CREATE FUNCTION dayu_shadow_o16._verify_history_capture_v1(
    p_capture json,p_created_at timestamptz,p_arm dayu_platform.quant_experiment_arms,
    p_opening_portfolio dayu_platform.shadow_portfolios,p_genesis dayu_platform.shadow_projection_receipts,
    p_opening dayu_platform.shadow_projection_receipts,p_funding json,p_funding_bytes bytea,
    p_opening_artifact json,p_opening_bytes bytea
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    original_experiment dayu_platform.quant_experiments;
    scope json;
    profile json;
    source_refs json[];
    family record;
    head json:=p_capture->'economic_head';
    commits json:=p_capture->'economic_commits';
    schema_name constant text:='investment.own-economic-capture';
BEGIN
    original_experiment:=json_populate_record(NULL::dayu_platform.quant_experiments,
        dayu_shadow_o16._decode_history_row_v1(10,p_capture->'scope'->'experiment'));
    -- Q15 本体状态和当前经济头可以推进，仅将创建时的不可变父项与封存值比较。
    IF NOT EXISTS (SELECT 1 FROM dayu_platform.shadow_portfolios p
        WHERE ROW(p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256,
                  p.base_currency,p.created_at,p.opening_manifest_sha256,p.funding_artifact_id,p.funding_artifact_version,
                  p.funding_artifact_content_sha256,p.funding_schema_name,p.funding_schema_version,p.funding_artifact_state,
                  p.opening_artifact_id,p.opening_artifact_version,p.opening_artifact_content_sha256,p.opening_schema_name,
                  p.opening_schema_version,p.opening_artifact_state)
          IS NOT DISTINCT FROM ROW(p_opening_portfolio.tenant_id,p_opening_portfolio.portfolio_id,
              p_opening_portfolio.portfolio_version,p_opening_portfolio.portfolio_sha256,p_opening_portfolio.base_currency,
              p_opening_portfolio.created_at,p_opening_portfolio.opening_manifest_sha256,p_opening_portfolio.funding_artifact_id,
              p_opening_portfolio.funding_artifact_version,p_opening_portfolio.funding_artifact_content_sha256,
              p_opening_portfolio.funding_schema_name,p_opening_portfolio.funding_schema_version,p_opening_portfolio.funding_artifact_state,
              p_opening_portfolio.opening_artifact_id,p_opening_portfolio.opening_artifact_version,
              p_opening_portfolio.opening_artifact_content_sha256,p_opening_portfolio.opening_schema_name,
              p_opening_portfolio.opening_schema_version,p_opening_portfolio.opening_artifact_state))
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.quant_experiments x
           WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)=
                 (p_arm.tenant_id,p_arm.experiment_id,p_arm.experiment_version,p_arm.experiment_config_sha256)
             AND (to_jsonb(x)-ARRAY['state','row_version','sealed_at','frozen_materialized_unit_count',
                       'frozen_materialized_unit_manifest_root_sha256'])=
                 (to_jsonb(original_experiment)-ARRAY['state','row_version','sealed_at','frozen_materialized_unit_count',
                       'frozen_materialized_unit_manifest_root_sha256']))
       OR original_experiment.state IS DISTINCT FROM 'RUNNING' OR p_opening.created_at>p_created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    scope:=json_build_object('tenant_id',p_arm.tenant_id,'portfolio',
        dayu_platform._encode_o16_opening_physical_row_v1(15,to_json(p_opening_portfolio)),
        'experiment',dayu_platform._encode_o16_opening_physical_row_v1(10,to_json(original_experiment)),
        'arm',dayu_platform._encode_o16_opening_physical_row_v1(11,to_json(p_arm)));
    PERFORM dayu_platform._rr_t_economicscopev1_0431fa0d(scope);
    profile:=json_build_object('profile_name','OWN_ECONOMIC_CAPTURE_V1','profile_version',1,
        'profile_binding_sha256','c15740c470672341971ad9e5e8d8734fbb26cff8070e8055236766f619366665',
        'producer_configuration_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_CAPTURE_SCOPE_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_arm.tenant_id,p_arm.experiment_id,
                p_arm.experiment_version,p_arm.experiment_config_sha256,p_arm.arm_id,p_opening_portfolio.portfolio_id,
                p_opening_portfolio.portfolio_version,p_opening_portfolio.portfolio_sha256),1)));
    source_refs:=ARRAY[dayu_platform.binding_pg_retained_source_v1(p_funding,'FUNDING',0),
        dayu_platform.binding_pg_retained_source_v1(p_opening_artifact,'OPENING',1)];
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(p_capture->'sources',p_arm.tenant_id,
        json_build_object('schema_name',schema_name,'schema_version',1),
        ARRAY[json_build_object('kind','FIELD','name','sources')]);
    IF (p_capture->'header')::jsonb IS DISTINCT FROM jsonb_build_object('schema',
           json_build_object('schema_name',schema_name,'schema_version',1),'tenant_id',p_arm.tenant_id,'profile',profile)
       OR p_capture->>'captured_at' IS DISTINCT FROM to_char(p_created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
       OR (p_capture->'scope')::jsonb IS DISTINCT FROM scope::jsonb
       OR head::jsonb IS DISTINCT FROM (scope->'portfolio')::jsonb
       OR (p_capture->'funding')::jsonb IS DISTINCT FROM p_funding::jsonb
       OR (p_capture->'opening')::jsonb IS DISTINCT FROM p_opening_artifact::jsonb
       OR (p_capture->'sources'->'sources')::jsonb IS DISTINCT FROM to_jsonb(source_refs)
       OR (p_capture->'supporting_rows')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR json_array_length(commits) IS DISTINCT FROM 2
       OR (commits->0)::jsonb IS DISTINCT FROM jsonb_build_object('economic_commit_ordinal',0,
           'authority_receipt',dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(p_genesis)),
           'complete_manifest',dayu_platform._o16_g02_economic_manifest_v1(p_genesis,p_funding,p_funding_bytes),
           'transactions',dayu_platform._o16_opening_rowset_v1(19,ARRAY[]::json[]),
           'postings',dayu_platform._o16_opening_rowset_v1(20,ARRAY[]::json[]),'supporting_rows','[]'::json)
       OR (commits->1)::jsonb IS DISTINCT FROM jsonb_build_object('economic_commit_ordinal',1,
           'authority_receipt',dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(p_opening)),
           'complete_manifest',dayu_platform._o16_g02_economic_manifest_v1(p_opening,p_opening_artifact,p_opening_bytes),
           'transactions',commits->1->'transactions','postings',commits->1->'postings',
           'supporting_rows',json_build_array(p_capture->'cash_accounts',p_capture->'position_lots')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    FOR family IN SELECT * FROM (VALUES ('reservations',18),('settlement_obligations',21),('settlement_events',75),
        ('orders',44),('admissions',43),('reservation_memberships',73),('order_events',45),('fills',46),('fee_accruals',47))
        AS f(name,ordinal) LOOP
        IF (p_capture->family.name)::jsonb IS DISTINCT FROM
            dayu_platform._o16_opening_rowset_v1(family.ordinal,ARRAY[]::json[])::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
        END IF;
    END LOOP;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._verify_history_capture_v1(json,timestamptz,dayu_platform.quant_experiment_arms,dayu_platform.shadow_portfolios,
    dayu_platform.shadow_projection_receipts,dayu_platform.shadow_projection_receipts,json,bytea,json,bytea)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._verify_history_capture_v1(json,timestamptz,dayu_platform.quant_experiment_arms,dayu_platform.shadow_portfolios,
    dayu_platform.shadow_projection_receipts,dayu_platform.shadow_projection_receipts,json,bytea,json,bytea)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_o16._project_history_arm_v1(
    p_q22 dayu_platform.baseline_allocation_batches,p_arm dayu_platform.quant_experiment_arms,
    p_batch dayu_platform.quant_decision_batches,p_members dayu_platform.quant_experiment_units[],
    p_slots dayu_platform.quant_decision_slots[],p_policy dayu_platform.quant_policy_snapshots,
    p_policy_artifact json,p_weight_artifact json,p_weight_document json,p_unit_policy_document json,
    p_lines dayu_platform.baseline_allocation_lines[]
) RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    fast_path boolean:=cardinality(p_members)=1 AND (p_members[1]).eligibility_result='ELIGIBLE';
    scope_identity json;
    baseline_execution json;
    capture_execution json;
    execution_tail json[];
    baseline_input record;
    capture record;
    capture_id uuid;
    retained json;
    opening record;
    receipts dayu_platform.shadow_projection_receipts[];
    original_batch dayu_platform.quant_decision_batches;
    baseline_scope json;
    policy_document json;
    programme json;
    programme_path json[]:=ARRAY[json_build_object('kind','FIELD','name','programme'),
        json_build_object('kind','FIELD','name','evidence_sources')];
    account json;
    sources json[];
    currency_unit json;
    snapshot_roster json[]:=ARRAY[]::json[];
    market_roster json[]:=ARRAY[]::json[];
    input_sources json;
    market_sources json;
    knowledge json;
    member dayu_platform.quant_experiment_units;
    original_unit dayu_platform.quant_experiment_units;
    unit_row json;
    unit_policy json;
    weight json;
    readback json;
    units json[]:=ARRAY[]::json[];
    plan jsonb[]:=ARRAY[]::jsonb[];
    item jsonb;
    evidence record;
    slot uuid;
    mark_price numeric;
    reference_price numeric;
    nav numeric;
    current_quantity numeric;
    requested_target numeric;
    target json;
    weight_ppm integer;
    lot_size numeric;
    sell_lot json;
    remaining_cash numeric;
    allocation record;
    expected dayu_platform.baseline_allocation_lines;
    actual dayu_platform.baseline_allocation_lines;
    lines json[]:=ARRAY[]::json[];
    digests record;
    encoded record;
    ids record;
    delta numeric;
    required_cash numeric;
    reason text;
    ordinal integer;
    invalid constant text:='SHADOW_O16_HISTORY_CONFLICT';
BEGIN
    scope_identity:=json_build_object('tenant_id',p_q22.tenant_id,'experiment_id',p_q22.experiment_id,
        'experiment_version',p_q22.experiment_version,'experiment_config_sha256',p_q22.experiment_config_sha256,
        'decision_batch_id',p_q22.decision_batch_id,'decision_batch_version',p_q22.decision_batch_version,
        'decision_batch_sha256',p_q22.decision_batch_sha256,'arm_id',p_arm.arm_id,'arm_code',p_arm.arm_code,
        'portfolio_id',p_q22.portfolio_id,'portfolio_version',p_q22.portfolio_version,'portfolio_sha256',p_q22.portfolio_sha256,
        'baseline_allocation_batch_id',p_q22.baseline_allocation_batch_id,'baseline_version',p_q22.baseline_version);
    SELECT * INTO STRICT ids FROM dayu_platform._derive_o16_baseline_ids_v2(p_q22);
    IF ROW(p_q22.state,p_q22.row_version,p_q22.baseline_version,p_q22.baseline_allocation_batch_id,
           p_q22.baseline_input_artifact_id,p_q22.expected_line_count)
       IS DISTINCT FROM ROW('SEALED',1,1,ids.baseline_id,ids.input_artifact_id,cardinality(p_members))
       OR ROW(p_q22.policy_snapshot_id,p_q22.policy_snapshot_version,p_q22.policy_snapshot_sha256)
       IS DISTINCT FROM ROW(p_policy.policy_snapshot_id,p_policy.policy_snapshot_version,p_policy.policy_snapshot_sha256)
       OR p_q22.created_at IS DISTINCT FROM p_q22.sealed_at OR NOT isfinite(p_q22.created_at)
       OR cardinality(p_lines) IS DISTINCT FROM cardinality(p_members) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF fast_path THEN
        member:=p_members[1];
        execution_tail:=ARRAY[to_json(member.unit_id),to_json(member.unit_version),to_json(member.unit_sha256),
            to_json(member.candidate_id),to_json(member.security_id)];
        capture_execution:=json_build_array(p_q22.tenant_id,p_q22.experiment_id,p_q22.experiment_version,
            p_q22.experiment_config_sha256,p_q22.decision_batch_id,p_q22.decision_batch_version,p_q22.decision_batch_sha256,
            member.unit_id,member.unit_version,member.unit_sha256,member.candidate_id,member.security_id,
            p_q22.portfolio_id,p_q22.portfolio_version,p_q22.portfolio_sha256);
    ELSE
        execution_tail:=ARRAY[to_json('C13'::text)];
        capture_execution:=json_build_array('C13',scope_identity);
    END IF;
    baseline_execution:=to_json(ARRAY[scope_identity]||execution_tail||ARRAY[to_json(p_q22.input_fingerprint)]);
    capture_id:=dayu_platform._economic_uuid_v1_internal(convert_to('O16_OWN_ECONOMIC_CAPTURE_V1:'
        ||dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_CAPTURE_ISSUANCE_V1',
            dayu_platform.encode_pg_retained_json_value_v1(capture_execution,1)),'UTF8'));
    SELECT * INTO STRICT baseline_input FROM dayu_shadow_o16._read_history_q02_v1(
        p_q22.tenant_id,ids.input_artifact_id,baseline_execution,false);
    SELECT * INTO STRICT capture FROM dayu_shadow_o16._read_history_q02_v1(p_q22.tenant_id,capture_id,capture_execution,true);
    IF ROW(p_q22.baseline_input_artifact_version,p_q22.baseline_input_artifact_content_sha256,p_q22.baseline_input_schema_name,
           p_q22.baseline_input_schema_version,p_q22.baseline_input_artifact_state,p_q22.created_at)
       IS DISTINCT FROM ROW((baseline_input.artifact).artifact_version,(baseline_input.artifact).artifact_content_sha256,
           (baseline_input.artifact).schema_name,(baseline_input.artifact).schema_version,(baseline_input.artifact).state,
           (baseline_input.artifact).created_at)
       OR (capture.artifact).created_at>p_q22.created_at
       OR (baseline_input.document->'own_economic_capture')::jsonb IS DISTINCT FROM capture.identity::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    retained:=capture.document;
    SELECT * INTO STRICT opening FROM dayu_shadow_o16._read_history_opening_v1(
        p_q22.tenant_id,p_q22.experiment_id,p_q22.experiment_version,p_q22.experiment_config_sha256,p_arm.arm_id,p_arm.arm_code,
        p_q22.portfolio_id,p_q22.portfolio_version,p_q22.portfolio_sha256,p_policy,retained);
    PERFORM dayu_shadow_o16._verify_history_capture_v1(retained,(capture.artifact).created_at,p_arm,opening.portfolio,
        opening.genesis_commit,opening.opening_commit,opening.funding_artifact,opening.funding_bytes,
        opening.opening_artifact,opening.opening_bytes);
    receipts:=ARRAY(
        SELECT native FROM dayu_shadow_o16._decode_history_rowset_v1(74,retained->'projection_receipts') decoded(row_value)
        CROSS JOIN LATERAL json_populate_record(NULL::dayu_platform.shadow_projection_receipts,decoded.row_value) native);

    original_batch:=json_populate_record(NULL::dayu_platform.quant_decision_batches,
        dayu_shadow_o16._decode_history_row_v1(13,baseline_input.document->'scope'->'decision_batch'));
    IF ROW(original_batch.input_state,original_batch.input_row_version,original_batch.sealed_at,original_batch.execution_state,
           original_batch.execution_row_version,original_batch.execution_closed_at,original_batch.execution_failure_code)
       IS DISTINCT FROM ROW('INPUT_COMPLETE',1,NULL::timestamptz,'OPEN',0,NULL::timestamptz,NULL::varchar)
       OR to_jsonb(original_batch)-ARRAY['input_state','input_row_version','sealed_at','execution_state','execution_row_version',
           'execution_closed_at','execution_failure_code','ineligible_finalization_state','ineligible_expected_treatment_count',
           'ineligible_expected_proposal_line_count','ineligible_treatment_root_sha256','ineligible_proposal_line_root_sha256',
           'ineligible_finalization_receipt_id','ineligible_finalization_receipt_version','ineligible_finalization_receipt_sha256',
           'ineligible_finalized_at','ineligible_finalization_row_version']
       IS DISTINCT FROM to_jsonb(p_batch)-ARRAY['input_state','input_row_version','sealed_at','execution_state','execution_row_version',
           'execution_closed_at','execution_failure_code','ineligible_finalization_state','ineligible_expected_treatment_count',
           'ineligible_expected_proposal_line_count','ineligible_treatment_root_sha256','ineligible_proposal_line_root_sha256',
           'ineligible_finalization_receipt_id','ineligible_finalization_receipt_version','ineligible_finalization_receipt_sha256',
           'ineligible_finalized_at','ineligible_finalization_row_version'] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    baseline_scope:=json_build_object('tenant_id',p_q22.tenant_id,'experiment',retained->'scope'->'experiment',
        'decision_batch',dayu_platform._encode_o16_opening_physical_row_v1(13,to_json(original_batch)),
        'arm',retained->'scope'->'arm','portfolio',retained->'economic_head',
        'baseline_allocation_batch_id',ids.baseline_id,'baseline_version',1);
    PERFORM dayu_platform._rr_t_baselinescopev1_7f26c0f2(baseline_scope);
    account:=json_build_object('opening',opening.opening_artifact,'funding_cash_ordinal',opening.funding_ordinal,
        'cash_account',retained->'cash_accounts'->'rows'->0);
    PERFORM dayu_platform._rr_t_accountselectionv1_2de9c9b7(account);
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(p_policy.policy_bytes);
    programme:=p_weight_document->'programme';
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(programme->'evidence_sources',p_q22.tenant_id,
        p_weight_document->'header'->'schema',programme_path);
    sources:=ARRAY(SELECT value FROM json_array_elements(programme->'evidence_sources'->'sources') WITH ORDINALITY ORDER BY ordinality);
    programme:=jsonb_set(programme::jsonb,ARRAY['evidence_sources'],
        dayu_platform._staged_o16_baseline_source_set_v1(p_q22.tenant_id,programme_path,sources)::jsonb,false)::json;
    PERFORM dayu_platform._rr_t_strategyprogrammev1_5910048c(programme);
    currency_unit:=policy_document->'currency_unit';

    -- 每个历史单元和交易臂分别用原审核来源确定 mark、reference 和整手。
    FOREACH member IN ARRAY p_members LOOP
        readback:=baseline_input.document->'units'->member.unit_ordinal;
        original_unit:=json_populate_record(NULL::dayu_platform.quant_experiment_units,
            dayu_shadow_o16._decode_history_row_v1(12,readback->'unit'));
        IF ROW(original_unit.unit_state,original_unit.row_version,original_unit.last_transition_source_kind,original_unit.evaluated_at)
           IS DISTINCT FROM ROW(member.eligibility_result,1,'ELIGIBILITY_RESOLUTION',NULL::timestamptz)
           OR to_jsonb(original_unit)-ARRAY['unit_state','row_version','last_transition_source_kind','transition_source_manifest_sha256','evaluated_at']
           IS DISTINCT FROM to_jsonb(member)-ARRAY['unit_state','row_version','last_transition_source_kind','transition_source_manifest_sha256','evaluated_at']
           OR (member.row_version=1 AND member IS DISTINCT FROM original_unit) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        unit_row:=dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(original_unit));
        slot:=NULL;
        IF member.eligibility_result='ELIGIBLE' THEN
            SELECT s.decision_slot_id INTO STRICT slot FROM unnest(p_slots) s
            WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.arm_id)=(member.unit_id,member.unit_version,member.unit_sha256,p_arm.arm_id);
        END IF;
        SELECT u.value,w.value INTO STRICT unit_policy,weight
        FROM json_array_elements(p_unit_policy_document->'unit_policies') u
        JOIN json_array_elements(p_weight_document->'strategy_weight_plan') w
          ON (w.value->>'security_id')::uuid=(u.value->>'security_id')::uuid
        WHERE (u.value->>'security_id')::uuid=member.security_id;
        SELECT * INTO STRICT evidence FROM dayu_shadow_o16._read_history_unit_market_v1(original_unit,slot);
        IF evidence.historical_instrument::jsonb IS DISTINCT FROM (unit_policy->'historical_instrument')::jsonb
           OR (knowledge IS NOT NULL AND evidence.knowledge::jsonb IS DISTINCT FROM knowledge::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        knowledge:=evidence.knowledge;
        IF fast_path THEN
            currency_unit:=unit_policy->'currency_unit';
            input_sources:=evidence.input_snapshot_sources;
        END IF;
        snapshot_roster:=snapshot_roster||ARRAY(
            SELECT value FROM json_array_elements(evidence.input_snapshot_sources->'sources') WITH ORDINALITY ORDER BY ordinality);
        market_roster:=market_roster||evidence.market_sources||ARRAY[
            dayu_platform.binding_pg_retained_source_v1(unit_policy->'execution_instrument'->'source','INSTRUMENT',0),
            dayu_platform.binding_pg_retained_source_v1(evidence.session_schedule_artifact,'CALENDAR',0)];
        plan:=array_append(plan,jsonb_build_object('ordinal',member.unit_ordinal,'unit',unit_row,
            'security_id',member.security_id,'declared_weight',weight,'lot_size',unit_policy->'lot_size',
            'mark',evidence.mark_selection,'mark_price_minor',evidence.mark_price_minor,
            'reference',CASE WHEN slot IS NULL THEN json_build_object('kind','NONE')
                ELSE json_build_object('kind','VALUE','value',evidence.reference_selection) END,
            'reference_price_minor',evidence.reference_price_minor,'eligibility_disposition',member.eligibility_result,
            'historical_instrument',unit_policy->'historical_instrument','execution_instrument',unit_policy->'execution_instrument',
            'source_evidence',evidence.unit_source_evidence));
    END LOOP;
    IF NOT fast_path THEN
        input_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_q22.tenant_id,
            ARRAY[json_build_object('kind','FIELD','name','input_snapshot_sources')],
            dayu_platform.firstunique_pg_retained_roster_v1(snapshot_roster));
    END IF;
    market_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_q22.tenant_id,
        ARRAY[json_build_object('kind','FIELD','name','market_sources')],dayu_platform.firstunique_pg_retained_roster_v1(market_roster));
    PERFORM dayu_platform._rr_t_knowledgewindowv1_a9ed219d(knowledge);
    PERFORM dayu_platform._rr_t_currencyunitv1_6fd1494e(currency_unit);
    IF EXISTS (SELECT 1 FROM unnest(opening.position_lots) l WHERE NOT EXISTS(
        SELECT 1 FROM unnest(plan) u WHERE (u->>'security_id')::uuid=l.security_id AND u->>'mark_price_minor' IS NOT NULL)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT (opening.cash).balance_minor+coalesce(sum(l.quantity*(u->>'mark_price_minor')::numeric),0) INTO nav
    FROM unnest(opening.position_lots) l JOIN unnest(plan) u ON (u->>'security_id')::uuid=l.security_id;
    PERFORM dayu_platform.fee_m_json_v1(nav);
    remaining_cash:=(opening.cash).balance_minor-(opening.cash).reserved_minor;

    -- 输入正文使用原顺序。预算再按 SELL 优先、原序分配，卖出收入不增加预算。
    FOR ordinal IN 0..cardinality(p_members)-1 LOOP
        item:=plan[ordinal+1];
        member:=p_members[ordinal+1];
        lot_size:=(item->>'lot_size')::numeric;
        reference_price:=(item->>'reference_price_minor')::numeric;
        weight_ppm:=(item->'declared_weight'->>'target_weight_ppm')::integer;
        SELECT coalesce(sum(l.settled_quantity),0) INTO current_quantity
        FROM unnest(opening.position_lots) l WHERE l.security_id=member.security_id;
        PERFORM dayu_platform.fee_m_json_v1(current_quantity);
        requested_target:=NULL;
        sell_lot:=json_build_object('kind','ABSENT');
        IF member.eligibility_result='ELIGIBLE' THEN
            IF reference_price IS NULL OR (weight_ppm<>0 AND reference_price=0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            requested_target:=CASE WHEN weight_ppm=0 THEN 0 ELSE div(nav*weight_ppm,1000000*reference_price) END;
            PERFORM dayu_platform.fee_m_json_v1(requested_target);
            IF requested_target<current_quantity THEN
                sell_lot:=dayu_shadow_o16._select_history_lot_v1(opening.opening_commit,opening.position_lots,
                    opening.transactions,opening.postings,member.security_id,lot_size,receipts);
            END IF;
        END IF;
        plan[ordinal+1]:=item||jsonb_build_object('current_quantity',current_quantity,
            'raw_settled_target_quantity',requested_target,'selected_sell_lot',sell_lot);
        target:=CASE WHEN requested_target IS NULL THEN json_build_object('kind','NONE')
                ELSE json_build_object('kind','VALUE','value',requested_target) END;
        units:=array_append(units,json_build_object('ordinal',member.unit_ordinal,'unit',item->'unit','declared_weight',item->'declared_weight',
            'mark',json_build_object('kind','VALUE','value',item->'mark'),'reference',item->'reference',
            'historical_instrument',json_build_object('kind','VALUE','value',item->'historical_instrument'),
            'execution_instrument',json_build_object('kind','VALUE','value',item->'execution_instrument'),
            'current_settled_quantity',current_quantity,'unsettled_quantity',0,'pending_buy_quantity',0,'pending_sell_quantity',0,
            'economic_target_quantity',target,'raw_settled_target_quantity',target,'settlement_account',account,
            'selected_sell_lot',sell_lot,'source_evidence',item->'source_evidence'));
    END LOOP;

    SELECT * INTO STRICT encoded FROM dayu_platform._encode_staged_o16_baseline_input_v1(
        p_q22.tenant_id,json_build_object('baseline_scope',baseline_scope,'programme',programme,'knowledge',knowledge,
            'input_snapshot_sources',input_sources,'policy',p_policy_artifact,'strategy_weights',p_weight_artifact,
            'own_economic_capture',capture.identity,'market_sources',market_sources,'funding',opening.funding_artifact,
            'opening',opening.opening_artifact,'derived_nav_minor',nav,'currency_unit',currency_unit,
            'first_capture_at',(capture.artifact).created_at,'retained_capture',retained),to_json(units),(baseline_input.artifact).inline_bytes);
    IF encoded.input_fingerprint IS DISTINCT FROM p_q22.input_fingerprint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT * INTO STRICT digests FROM dayu_platform._derive_o16_baseline_digests_v2(p_q22,p_lines);
    IF digests.baseline_sha256 IS DISTINCT FROM p_q22.baseline_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR item IN SELECT u FROM unnest(plan) u
        ORDER BY ((u->>'raw_settled_target_quantity')::numeric<(u->>'current_quantity')::numeric) DESC NULLS LAST,
            (u->>'ordinal')::integer LOOP
        ordinal:=(item->>'ordinal')::integer;
        member:=p_members[ordinal+1];
        actual:=p_lines[ordinal+1];
        current_quantity:=(item->>'current_quantity')::numeric;
        requested_target:=(item->>'raw_settled_target_quantity')::numeric;
        lot_size:=(item->>'lot_size')::numeric;
        reference_price:=(item->>'reference_price_minor')::numeric;
        IF member.eligibility_result='INELIGIBLE' THEN
            delta:=0;
            required_cash:=0;
            reason:='UNIT_INELIGIBLE';
        ELSE
            SELECT * INTO STRICT allocation FROM dayu_platform._allocate_staged_o16_opening_v1(
                p_policy,current_quantity,requested_target,lot_size,reference_price,remaining_cash,
                coalesce((item->'selected_sell_lot'->>'available_quantity')::numeric,0));
            delta:=allocation.quantity;
            required_cash:=allocation.required_cash;
            reason:=allocation.hold_reason;
        END IF;
        remaining_cash:=remaining_cash-required_cash;
        expected:=jsonb_populate_record(NULL::dayu_platform.baseline_allocation_lines,to_jsonb(member)||scope_identity::jsonb);
        expected.line_ordinal:=ordinal;
        expected.current_quantity:=current_quantity;
        expected.baseline_target_quantity:=current_quantity+delta;
        expected.delta_quantity:=delta;
        expected.side:=CASE WHEN delta>0 THEN 'BUY' WHEN delta<0 THEN 'SELL' ELSE 'HOLD' END;
        expected.risk_direction:=CASE WHEN delta>0 THEN 'INCREASING' WHEN delta<0 THEN 'REDUCING' ELSE 'NEUTRAL' END;
        expected.lot_size:=lot_size;
        expected.reference_price_minor:=reference_price;
        expected.required_cash_minor:=required_cash;
        expected.no_trade_reason:=reason;
        expected.eligibility_disposition:=member.eligibility_result;
        expected.created_at:=p_q22.created_at;
        expected.baseline_sha256:=p_q22.baseline_sha256;
        expected.line_sha256:=digests.line_sha256s[ordinal+1];
        IF expected IS DISTINCT FROM actual THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;

    FOREACH actual IN ARRAY p_lines LOOP
        lines:=array_append(lines,json_build_object('line_ordinal',actual.line_ordinal,'line_sha256',actual.line_sha256,
            'unit_id',actual.unit_id,'unit_version',actual.unit_version,'unit_sha256',actual.unit_sha256,
            'candidate_id',actual.candidate_id,'security_id',actual.security_id,'side',actual.side));
    END LOOP;
    RETURN json_build_object('arm_id',p_q22.arm_id,'arm_code',p_q22.arm_code,
        'portfolio_id',p_q22.portfolio_id,'portfolio_version',p_q22.portfolio_version,'portfolio_sha256',p_q22.portfolio_sha256,
        'baseline_allocation_batch_id',p_q22.baseline_allocation_batch_id,'baseline_version',p_q22.baseline_version,
        'baseline_sha256',p_q22.baseline_sha256,'lines',to_json(lines),
        'baseline_input',baseline_input.identity::jsonb||jsonb_build_object(
            'inline_bytes_sha256',encode(sha256((baseline_input.artifact).inline_bytes),'hex')),
        'own_capture',capture.identity::jsonb||jsonb_build_object(
            'inline_bytes_sha256',encode(sha256((capture.artifact).inline_bytes),'hex')));
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._project_history_arm_v1(dayu_platform.baseline_allocation_batches,dayu_platform.quant_experiment_arms,
    dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units[],dayu_platform.quant_decision_slots[],
    dayu_platform.quant_policy_snapshots,json,json,json,json,dayu_platform.baseline_allocation_lines[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._project_history_arm_v1(dayu_platform.baseline_allocation_batches,dayu_platform.quant_experiment_arms,
    dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units[],dayu_platform.quant_decision_slots[],
    dayu_platform.quant_policy_snapshots,json,json,json,json,dayu_platform.baseline_allocation_lines[])
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 冷读先锁定逻辑 scope（同一快照），再确认物理父子全集与原工件。
CREATE FUNCTION dayu_shadow_o16._read_cohort_history_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character
) RETURNS TABLE (disposition text,receipt json) LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    own_scope jsonb;
    cohort record;
    arm dayu_platform.quant_experiment_arms;
    q22_scope dayu_platform.baseline_allocation_batches;
    q22 dayu_platform.baseline_allocation_batches;
    q22_count bigint;
    q23_count bigint;
    q02_count bigint;
    expected_ids uuid[]:=ARRAY[]::uuid[];
    expected_inputs uuid[]:=ARRAY[]::uuid[];
    ids record;
    input_candidate record;
    candidate_execution jsonb;
    candidate_batch jsonb;
    lines dayu_platform.baseline_allocation_lines[];
    arms json[]:=ARRAY[]::json[];
    invalid constant text:='SHADOW_O16_HISTORY_CONFLICT';
BEGIN
    IF NOT EXISTS (SELECT 1 FROM dayu_platform.quant_decision_batches b
        JOIN dayu_platform.quant_experiments e USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)=
              (p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha)) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_o08_policy_source._assert_native_q02_guard_v1();
    SELECT * INTO STRICT cohort FROM dayu_shadow_o16._read_history_cohort_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);

    own_scope:=jsonb_build_object('tenant_id',p_tenant,'experiment_id',p_experiment,'experiment_version',p_experiment_version,
        'experiment_config_sha256',p_experiment_sha,'decision_batch_id',p_batch,'decision_batch_version',p_batch_version,
        'decision_batch_sha256',p_batch_sha);
    q22_scope:=jsonb_populate_record(NULL::dayu_platform.baseline_allocation_batches,own_scope);
    q22_scope.baseline_version:=1;
    FOR arm IN SELECT a.* FROM dayu_platform.quant_experiment_arms a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)=
              (p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],a.arm_code::text) LOOP
        q22_scope.arm_id:=arm.arm_id;
        q22_scope.arm_code:=arm.arm_code;
        SELECT p.portfolio_id,p.portfolio_version,p.portfolio_sha256
        INTO STRICT q22_scope.portfolio_id,q22_scope.portfolio_version,q22_scope.portfolio_sha256
        FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code)=
              (p_tenant,p_experiment,p_experiment_version,p_experiment_sha,arm.arm_id,arm.arm_code);
        SELECT * INTO STRICT ids FROM dayu_platform._derive_o16_baseline_ids_v2(q22_scope);
        expected_ids:=array_append(expected_ids,ids.baseline_id);
        expected_inputs:=array_append(expected_inputs,ids.input_artifact_id);
    END LOOP;

    SELECT count(*) INTO q22_count FROM dayu_platform.baseline_allocation_batches b
    WHERE b.tenant_id=p_tenant AND
        (b.baseline_allocation_batch_id=ANY(expected_ids) OR
        (b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,b.decision_batch_version,
         b.decision_batch_sha256)=(p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha));
    SELECT count(*) INTO q23_count FROM dayu_platform.baseline_allocation_lines l
    WHERE l.tenant_id=p_tenant AND
        (l.baseline_allocation_batch_id=ANY(expected_ids) OR
        (l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.decision_batch_id,l.decision_batch_version,
         l.decision_batch_sha256)=(p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha));
    SELECT count(*) INTO q02_count FROM dayu_platform.quant_artifacts a
    WHERE a.tenant_id=p_tenant AND a.artifact_id=ANY(expected_inputs);

    -- 非派生 ID 的 Q02 只要发行前像或正文 Q13 能单独证明同域，就属于冲突。
    FOR input_candidate IN SELECT a.producer_receipt_bytes,a.inline_bytes FROM dayu_platform.quant_artifacts a
        WHERE a.tenant_id=p_tenant AND a.schema_name='investment.baseline-input-snapshot'
          AND NOT a.artifact_id=ANY(expected_inputs) LOOP
        BEGIN
            candidate_execution:=convert_from(decode(
                convert_from(input_candidate.producer_receipt_bytes,'UTF8')::jsonb
                    ->'authentication'->>'execution_bytes_base64','base64'),'UTF8')::jsonb;
        EXCEPTION WHEN data_exception THEN
            candidate_execution:=NULL;
        END;
        IF (candidate_execution->0) @> own_scope THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 沿用原保留正文的字节上限。仅为判定冲突提取 Q13，完整验收另行执行。
        IF octet_length(input_candidate.inline_bytes) BETWEEN 1 AND 402653184 THEN
            BEGIN
                candidate_batch:=dayu_shadow_o16._decode_history_row_v1(13,
                    convert_from(input_candidate.inline_bytes,'UTF8')::json->'scope'->'decision_batch')::jsonb;
            EXCEPTION WHEN check_violation OR data_exception THEN
                candidate_batch:=NULL;
            END;
            IF candidate_batch @> own_scope THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
    END LOOP;

    IF ROW(q22_count,q23_count,q02_count)=(0,0,0) THEN
        disposition:='ABSENT';
        receipt:=NULL;
        RETURN NEXT;
        RETURN;
    END IF;
    IF cardinality(expected_ids)<>3 OR q22_count<>3 OR q02_count<>3
       OR q23_count IS DISTINCT FROM 3::bigint*cardinality(cohort.members) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR arm IN SELECT a.* FROM dayu_platform.quant_experiment_arms a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)=
              (p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],a.arm_code::text) LOOP
        SELECT b.* INTO STRICT q22 FROM dayu_platform.baseline_allocation_batches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,
               b.baseline_allocation_batch_id,b.baseline_version)=
              (p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
               arm.arm_id,arm.arm_code,expected_ids[cardinality(arms)+1],1);
        SELECT array_agg(l ORDER BY l.line_ordinal) INTO lines FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version)=(p_tenant,q22.baseline_allocation_batch_id,1);
        arms:=array_append(arms,dayu_shadow_o16._project_history_arm_v1(q22,arm,cohort.batch,cohort.members,cohort.slots,
           cohort.policy,cohort.policy_artifact,cohort.weight_artifact,cohort.weight_document,cohort.unit_policy_document,lines));
    END LOOP;
    disposition:='FOUND';
    receipt:=json_build_object('arms',to_json(arms));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR data_exception THEN
    disposition:='CONFLICT';
    receipt:=NULL;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_cohort_history_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_cohort_history_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
