-- O09 仅封存已通过 O11 和 O10 的单批次、单合格单元 BUY/VETO 人口。
-- 依赖已安装的原生 C10/C12/C13 和 QPOP。人口字节由原 QPOP 生成。
DO $install$
BEGIN
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR to_regprocedure('dayu_platform._read_o10_buy_veto_unit_v1(dayu_platform.quant_experiment_units)') IS NULL
       OR EXISTS (
           SELECT 1 FROM (VALUES
               ('dayu_platform.guard_q010_storage_v1()',
                'fab0ebf64c7205212f9f639081359f03a2ad7b7076eb880193e07054ec94b34d'),
               ('dayu_platform.guard_q012_storage_v1()',
                '921cd44c7069ed2f640f45bd752eb849ea67b687b12c4a8148bc63df5150eed8'),
               ('dayu_platform.guard_q013_storage_v1()',
                '7dd9ede49153f432b65619c992fdd92cc64aabb325d3a6e5d5c117318f4b2f44'),
               ('dayu_platform.experiment_frozen_unit_population_root_v1(uuid,uuid,bigint)',
                '47081c0de8fdbfeff43c85bf62d44d51e7775464a5e69654e1d454e33daa7b0a'),
               ('dayu_platform.guard_q012_experiment_population_v1()',
                'f1279b12760019f3e0229631d4b83db62a516dc639df0fa249b3150e6a8f54d1'),
               ('dayu_platform.guard_q013_experiment_population_v1()',
                'e1f36d26bb3321c29229e0bb3edfb55bf3dd7e929401fdf9769fe8a17e43d2d9'),
               ('dayu_platform.guard_q010_population_freeze_v1()',
                '843bc089b7ccec23906aa4035d85b15760135c286017d8e30b0013590a88e9b3'),
               ('dayu_platform.guard_experiment_population_frozen_exact_v1()',
                '3d964c2f03f48fa8de887ab1f7bb96045e2a4b3f80aaefaa2b6363df5abcf69c')
           ) g(signature,body_sha256)
           LEFT JOIN pg_catalog.pg_proc p ON p.oid=to_regprocedure(g.signature)
           WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole
             OR NOT p.prosecdef OR p.prokind<>'f' OR p.provolatile<>'v' OR p.proparallel<>'u'
             OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
             OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM g.body_sha256
       ) OR EXISTS (
           SELECT 1 FROM (VALUES
             ('quant_experiments','tr_q010_storage_v1','guard_q010_storage_v1',27,false),
             ('quant_experiment_units','tr_q012_storage_v1','guard_q012_storage_v1',27,false),
             ('quant_decision_batches','tr_q013_storage_v1','guard_q013_storage_v1',27,false),
             ('quant_experiments','tr_q010_population_freeze_v1','guard_q010_population_freeze_v1',19,false),
             ('quant_experiment_units','tr_q012_experiment_population_v1','guard_q012_experiment_population_v1',31,false),
             ('quant_decision_batches','tr_q013_experiment_population_v1','guard_q013_experiment_population_v1',7,false),
             ('quant_experiments','ct_experiment_population_frozen_exact','guard_experiment_population_frozen_exact_v1',29,true),
             ('quant_experiment_units','ct_experiment_population_frozen_exact','guard_experiment_population_frozen_exact_v1',29,true),
             ('quant_decision_batches','ct_experiment_population_frozen_exact','guard_experiment_population_frozen_exact_v1',29,true)
           ) g(relation_name,trigger_name,function_name,trigger_type,deferred)
           WHERE NOT EXISTS (
               SELECT 1 FROM pg_catalog.pg_trigger t
               WHERE t.tgrelid=to_regclass('dayu_platform.'||g.relation_name)
                 AND t.tgname=g.trigger_name AND t.tgfoid=to_regprocedure('dayu_platform.'||g.function_name||'()')
                 AND t.tgtype=g.trigger_type AND t.tgenabled IN ('O','A')
                 AND t.tgdeferrable=g.deferred AND t.tginitdeferred=g.deferred
                 AND t.tgnargs=0 AND t.tgqual IS NULL AND t.tgattr::text=''
           )
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O09_BUY_VETO_INSTALL_CONFLICT';
    END IF;
END;
$install$;

-- 参数为实验全键。返回已持久化 Q10；人口、调用条件或 CAS 不合时拒绝封存。
CREATE FUNCTION dayu_platform.freeze_o09_buy_veto_population_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64)
) RETURNS dayu_platform.quant_experiments
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments;
    batch dayu_platform.quant_decision_batches;
    unit dayu_platform.quant_experiment_units;
    expected dayu_platform.quant_experiments;
    written dayu_platform.quant_experiments;
    member_count integer;
    transitioned_at timestamptz;
    population_root character(64);
    invalid constant text:='O09_BUY_VETO_POPULATION_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O09_BUY_VETO_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;

    -- QPOP 固定 Q10→Q13→Q12 锁序。按原实验主键读取全体，STRICT 拒绝空或额外人口。
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
    FOR UPDATE NOWAIT;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
    FOR UPDATE NOWAIT;
    GET DIAGNOSTICS member_count = ROW_COUNT;
    IF member_count<>1 OR batch.experiment_config_sha256 IS DISTINCT FROM p_experiment_hash
       OR (batch.input_state,batch.execution_state,batch.expected_unit_count,batch.eligible_unit_count,
           batch.ineligible_unit_count,batch.expected_slot_count) IS DISTINCT FROM ('FROZEN','ALL_SLOTS_TERMINAL',1,1,0,3)
       OR (unit.experiment_config_sha256,unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256,
           unit.unit_ordinal,unit.eligibility_result,unit.unit_state) IS DISTINCT FROM
          (p_experiment_hash,batch.decision_batch_id,batch.decision_batch_version,batch.decision_batch_sha256,
           0,'ELIGIBLE','OUTCOME_PENDING')
       OR (isfinite(batch.sealed_at) AND batch.sealed_at=batch.execution_closed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF unit IS DISTINCT FROM dayu_platform._read_o10_buy_veto_unit_v1(unit) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.recorded_at INTO STRICT transitioned_at FROM dayu_o10_stage.buy_veto_unit_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.decision_batch_id,r.decision_batch_version,r.decision_batch_sha256)
        =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.experiment_config_sha256,
          unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256);
    population_root:=dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant,p_experiment,p_experiment_version);
    IF (population_root COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF experiment.state='FROZEN' THEN
        IF (experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256)
               IS DISTINCT FROM (member_count,population_root)
           OR (isfinite(experiment.sealed_at) AND experiment.sealed_at>=transitioned_at
               AND experiment.sealed_at>=experiment.created_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN experiment;
    END IF;
    IF experiment.state IS DISTINCT FROM 'RUNNING' OR experiment.sealed_at IS NOT NULL
       OR experiment.frozen_materialized_unit_count IS NOT NULL
       OR experiment.frozen_materialized_unit_manifest_root_sha256 IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    expected:=experiment;
    expected.state:='FROZEN';
    expected.row_version:=experiment.row_version+1;
    expected.sealed_at:=clock_timestamp();
    expected.frozen_materialized_unit_count:=member_count;
    expected.frozen_materialized_unit_manifest_root_sha256:=population_root;
    IF (isfinite(expected.sealed_at) AND expected.sealed_at>=transitioned_at
        AND expected.sealed_at>=experiment.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    UPDATE dayu_platform.quant_experiments e SET state=expected.state,row_version=expected.row_version,
        sealed_at=expected.sealed_at,frozen_materialized_unit_count=expected.frozen_materialized_unit_count,
        frozen_materialized_unit_manifest_root_sha256=expected.frozen_materialized_unit_manifest_root_sha256
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
          =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e IS NOT DISTINCT FROM experiment
    RETURNING e.* INTO STRICT written;
    IF written IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN written;
EXCEPTION
    WHEN lock_not_available THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O09_BUY_VETO_POPULATION_LOCKED';
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform.freeze_o09_buy_veto_population_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.freeze_o09_buy_veto_population_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.freeze_o09_buy_veto_population_v1(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (state,row_version,sealed_at,frozen_materialized_unit_count,frozen_materialized_unit_manifest_root_sha256)
    ON dayu_platform.quant_experiments TO dayu_platform_function_owner;
