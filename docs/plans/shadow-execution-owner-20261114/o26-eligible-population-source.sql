-- 原 C13 锁内读取完整 Q12/Q14 人口。O16 使用全批，O26 另核对请求单元。
CREATE FUNCTION dayu_platform._read_staged_c13_population_v1(
    p_tenant pg_catalog.uuid, p_experiment pg_catalog.uuid, p_experiment_version pg_catalog.int8,
    p_experiment_sha pg_catalog.bpchar, p_batch pg_catalog.uuid, p_batch_version pg_catalog.int8,
    p_batch_sha pg_catalog.bpchar,p_retained boolean DEFAULT false
)
RETURNS TABLE (
    experiment dayu_platform.quant_experiments,
    batch dayu_platform.quant_decision_batches,
    members dayu_platform.quant_experiment_units[],
    slots dayu_platform.quant_decision_slots[]
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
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

    -- Preserve the adopted Q10 -> Q13 -> Q12 lock order. The native Q14
    -- INSERT guard takes the same locks and admits slots only in MATERIALIZING.
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
    FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha)
    FOR UPDATE;
    IF (ROW(experiment.state,batch.input_state,batch.input_row_version,batch.sealed_at,
            batch.execution_state,batch.execution_row_version,batch.execution_closed_at,batch.execution_failure_code)
        IS NOT DISTINCT FROM ROW('RUNNING','INPUT_COMPLETE',1,NULL,'OPEN',0,NULL,NULL)
        OR (p_retained IS TRUE AND experiment.state IN ('RUNNING','FROZEN','EVALUATED')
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
        FOR SHARE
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

ALTER FUNCTION dayu_platform._read_staged_c13_population_v1(uuid,uuid,bigint,character,uuid,bigint,character,boolean)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_c13_population_v1(uuid,uuid,bigint,character,uuid,bigint,character,boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._read_o26_eligible_population_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid
) RETURNS TABLE (experiment dayu_platform.quant_experiments,batch dayu_platform.quant_decision_batches,
    unit dayu_platform.quant_experiment_units,slots dayu_platform.quant_decision_slots[])
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    population record;
    invalid constant text:='O26_ELIGIBLE_POPULATION_SOURCE_INVALID';
BEGIN
    SELECT * INTO STRICT population FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    experiment:=population.experiment;
    batch:=population.batch;
    SELECT m.* INTO STRICT unit FROM unnest(population.members) m
    WHERE (m.unit_id,m.unit_version,m.unit_sha256,m.candidate_id,m.security_id)
        =(p_unit,p_unit_version,p_unit_sha,p_candidate,p_security);
    IF (unit.unit_state,unit.eligibility_result,unit.row_version,unit.last_transition_source_kind,unit.evaluated_at)
        IS DISTINCT FROM ('ELIGIBLE','ELIGIBLE',1,'ELIGIBILITY_RESOLUTION',NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    slots:=ARRAY(SELECT s FROM unnest(population.slots) s
        WHERE (s.unit_id,s.unit_version,s.unit_sha256)=(p_unit,p_unit_version,p_unit_sha)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],s.arm_code::text));
    IF cardinality(slots) IS DISTINCT FROM 3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_o26_eligible_population_v1(
    pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,
    pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.uuid
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o26_eligible_population_v1(
    pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,
    pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.uuid
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
