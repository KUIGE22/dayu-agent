-- O38 隔离候选。对同一 Q53/Q12 的三个完整 Q56 源生成固定方向的比较。
-- 依赖 O33 的同截面阶段/不可变守卫；本文件不增加对 Q56 的写权限。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin' OR 6<>(
        SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger t
        WHERE t.tgrelid IN ('dayu_platform.unit_outcomes'::pg_catalog.regclass,'dayu_platform.pair_deltas'::pg_catalog.regclass)
          AND t.tgenabled='A' AND NOT t.tgisinternal
          AND (t.tgname,t.tgfoid,t.tgtype) IN (
            ('outcome_final_stage_guard_v1',
             'dayu_platform._outcome_final_stage_guard_v1()'::pg_catalog.regprocedure,7),
            ('outcome_final_no_change_v1',
             'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,27),
            ('outcome_final_no_truncate_v1',
             'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,34))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_OUTCOME_PAIR_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE FUNCTION dayu_platform._outcome_pair_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_left dayu_platform.unit_outcomes,p_right dayu_platform.unit_outcomes
) RETURNS dayu_platform.pair_deltas
LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.pair_deltas%ROWTYPE;
BEGIN
    expected:=jsonb_populate_record(NULL::dayu_platform.pair_deltas,to_jsonb(p_common)||jsonb_build_object(
        'decision_batch_id',p_left.decision_batch_id,'decision_batch_version',p_left.decision_batch_version,
        'decision_batch_sha256',p_left.decision_batch_sha256,'unit_id',p_left.unit_id,'unit_version',p_left.unit_version,
        'unit_sha256',p_left.unit_sha256,'candidate_id',p_left.candidate_id,'security_id',p_left.security_id,
        'left_arm_id',p_left.arm_id,'left_arm_code',p_left.arm_code,'left_outcome_sha256',p_left.outcome_sha256,
        'left_itt_state',p_left.itt_state,'right_arm_id',p_right.arm_id,'right_arm_code',p_right.arm_code,
        'right_outcome_sha256',p_right.outcome_sha256,'right_itt_state',p_right.itt_state,
        'algorithm_version',1,'metric_code','REALIZED_METRIC_PPM','created_at',NULL));
    expected.comparison_state:=CASE
        WHEN p_left.realized_metric_ppm IS NULL AND p_right.realized_metric_ppm IS NULL THEN 'BOTH_MISSING'
        WHEN p_left.realized_metric_ppm IS NULL THEN 'LEFT_MISSING'
        WHEN p_right.realized_metric_ppm IS NULL THEN 'RIGHT_MISSING'
        ELSE 'COMPARABLE' END;
    expected.missing_reason:=CASE WHEN expected.comparison_state<>'COMPARABLE' THEN expected.comparison_state END;
    expected.delta_value:=p_right.realized_metric_ppm::numeric-p_left.realized_metric_ppm::numeric;
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_PAIR_INPUT_V1',jsonb_build_object(
        'boundary',jsonb_build_array(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
            p_common.experiment_config_sha256,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
            p_common.outcome_snapshot_sha256,p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,
            p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version,p_common.evaluation_policy_sha256),
        'algorithm_version',expected.algorithm_version,'metric_code',expected.metric_code,
        'left',to_jsonb(p_left),'right',to_jsonb(p_right)));
    RETURN expected;
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_pair_hash_v1(p_row dayu_platform.pair_deltas)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    -- 原投影为 numeric(38,12)，按精确十进制文本编码，避免整数 JSON 编码拒绝尺度。
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_PAIR_ROW_V1',
        (to_jsonb(p_row)-'comparison_sha256')||jsonb_build_object('delta_value',p_row.delta_value::text));
$body$;

CREATE FUNCTION dayu_platform.generate_pair_delta_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),p_unit uuid,p_version bigint,p_hash character(64)
) RETURNS SETOF dayu_platform.pair_deltas
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    arms uuid[];
    sources dayu_platform.unit_outcomes[];
    source dayu_platform.unit_outcomes%ROWTYPE;
    pair record;
    expected dayu_platform.pair_deltas%ROWTYPE;
    stored dayu_platform.pair_deltas%ROWTYPE;
    population bigint;
    stamp timestamptz;
    invalid constant text:='COMMON_OUTCOME_PAIR_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='COMMON_OUTCOME_PAIR_REQUIRES_REPEATABLE_READ';
    END IF;
    -- O33/O37 同序：先实验，再截面。父锁序列化 O33 暂存、最终封存和重放。
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR common.cut_sealed_at IS NULL
       OR common.expected_pair_comparison_count<3 OR common.cost_set_state<>'SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_version,p_hash)
      AND (u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
        =(common.horizon_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256);
    -- Q10 行锁和原生 Q11 父外键约束新成员；Q56 双向验证直接绑定三个 Q11 身份。
    SELECT array_agg(a.arm_id ORDER BY array_position(ARRAY['Q0','A1','A2']::text[],a.arm_code::text)) INTO arms
    FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash);
    IF cardinality(arms) IS DISTINCT FROM 3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT array_agg(o ORDER BY array_position(ARRAY['Q0','A1','A2']::text[],o.arm_code::text)) INTO sources
    FROM (
        SELECT o.* FROM dayu_platform.unit_outcomes o
        WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
               o.outcome_snapshot_id,o.outcome_snapshot_version,o.unit_id,o.unit_version)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_unit,p_version)
        ORDER BY array_position(ARRAY['Q0','A1','A2']::text[],o.arm_code::text),o.arm_id FOR KEY SHARE
    ) o;
    IF cardinality(sources) IS DISTINCT FROM 3
       OR ARRAY[(sources[1]).arm_code,(sources[2]).arm_code,(sources[3]).arm_code] IS DISTINCT FROM ARRAY['Q0','A1','A2']::varchar[]
       OR ARRAY[(sources[1]).arm_id,(sources[2]).arm_id,(sources[3]).arm_id] IS DISTINCT FROM arms THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH source IN ARRAY sources LOOP
        IF ROW(source.outcome_snapshot_sha256,source.horizon_id,source.cost_cutoff_at,source.cost_set_id,
               source.cost_set_version,source.cost_set_sha256,source.evaluation_version,source.decision_batch_id,
               source.decision_batch_version,source.decision_batch_sha256,source.unit_sha256,source.candidate_id,source.security_id,
               source.eligibility_result,source.ineligible_reason,source.eligibility_policy_version,source.eligibility_policy_sha256,
               source.eligibility_input_sha256,source.eligibility_receipt_id,source.eligibility_receipt_version,source.eligibility_receipt_sha256)
           IS DISTINCT FROM ROW(common.outcome_snapshot_sha256,common.horizon_id,common.cost_cutoff_at,common.cost_set_id,
               common.cost_set_version,common.cost_set_sha256,common.evaluation_version,unit.decision_batch_id,
               unit.decision_batch_version,unit.decision_batch_sha256,unit.unit_sha256,unit.candidate_id,unit.security_id,
               unit.eligibility_result,unit.ineligible_reason,unit.eligibility_policy_version,unit.eligibility_policy_sha256,
               unit.eligibility_input_sha256,unit.eligibility_receipt_id,unit.eligibility_receipt_version,unit.eligibility_receipt_sha256)
           OR source.created_at<common.cut_sealed_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    SELECT count(*) INTO population FROM dayu_platform.pair_deltas p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.outcome_snapshot_id,p.outcome_snapshot_version,p.unit_id,p.unit_version)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_unit,p_version);
    IF population NOT IN (0,3) OR (population=0 AND common.snapshot_state<>'CUT_SEALED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF population=0 THEN
        stamp:=clock_timestamp();
        IF stamp<greatest(common.cut_sealed_at,(sources[1]).created_at,(sources[2]).created_at,(sources[3]).created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    FOR pair IN SELECT * FROM (VALUES (1,2),(1,3),(2,3)) p(left_idx,right_idx) ORDER BY left_idx,right_idx LOOP
        expected:=dayu_platform._outcome_pair_expected_v1(common,sources[pair.left_idx],sources[pair.right_idx]);
        IF population=3 THEN
            SELECT p.* INTO STRICT stored FROM dayu_platform.pair_deltas p
            WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.outcome_snapshot_id,
                   p.outcome_snapshot_version,p.unit_id,p.unit_version,p.left_arm_code,p.right_arm_code)
                =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_unit,p_version,
                  expected.left_arm_code,expected.right_arm_code);
            expected.created_at:=stored.created_at;
            IF expected.created_at<greatest(common.cut_sealed_at,(sources[pair.left_idx]).created_at,(sources[pair.right_idx]).created_at)
               OR (stamp IS NOT NULL AND stamp<>expected.created_at) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            stamp:=expected.created_at;
        ELSE
            expected.created_at:=stamp;
        END IF;
        expected.comparison_sha256:=dayu_platform._outcome_pair_hash_v1(expected);
        IF population=0 THEN
            INSERT INTO dayu_platform.pair_deltas AS p SELECT (expected).* RETURNING p.* INTO STRICT stored;
        END IF;
        IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        RETURN NEXT stored;
    END LOOP;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_pair_expected_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.unit_outcomes,dayu_platform.unit_outcomes) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_pair_hash_v1(dayu_platform.pair_deltas) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_pair_delta_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._outcome_pair_expected_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.unit_outcomes,dayu_platform.unit_outcomes),dayu_platform._outcome_pair_hash_v1(dayu_platform.pair_deltas),
    dayu_platform.generate_pair_delta_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.generate_pair_delta_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) TO dayu_platform_system_executor;
GRANT SELECT(tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code)
    ON dayu_platform.quant_experiment_arms TO dayu_platform_function_owner;
-- Q56 的 ALWAYS 不可变守卫拒绝 UPDATE，列权限用于锁已绑定的原生源行。
GRANT SELECT,UPDATE(outcome_sha256) ON dayu_platform.unit_outcomes TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.pair_deltas TO dayu_platform_function_owner;
