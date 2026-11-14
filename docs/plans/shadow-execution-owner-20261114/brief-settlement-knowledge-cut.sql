-- O42 分阶段内部读回：从原 Q79 捕获 Q78，再以不可变 Q75 历史重建义务集合。
-- 同截点内部读者可使用 CUT_SEALED；Q68 对外封存仍须检查 SEALED。
CREATE FUNCTION dayu_platform._read_brief_settlement_cut_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
) RETURNS TABLE(
    obligation_event dayu_platform.shadow_settlement_obligation_events,is_open boolean,boundary_state varchar(12)
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    scope dayu_platform.settlement_knowledge_heads%ROWTYPE;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    root_sha character(64);
    commit_sha character(64);
    invalid constant text:='SETTLEMENT_OBLIGATION_EVENT_GAP';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version) IN (('CUT_SEALED',1),('SEALED',2))
      AND s.cost_set_state='SEALED' AND isfinite(s.cut_sealed_at);
    IF common IS DISTINCT FROM p_common
       OR ROW(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
          IS DISTINCT FROM ROW(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
       OR (p_cut.knowledge_commit_ordinal>=0 AND isfinite(p_cut.created_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 原哈希原语只读取 Q79 的实验身份，从未用当前头来选择历史。
    scope.tenant_id:=common.tenant_id;
    scope.experiment_id:=common.experiment_id;
    scope.experiment_version:=common.experiment_version;
    scope.experiment_config_sha256:=common.experiment_config_sha256;
    FOR k IN
        SELECT x.* FROM dayu_platform.settlement_knowledge_commits x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
            =(scope.tenant_id,scope.experiment_id,scope.experiment_version,scope.experiment_config_sha256)
          AND x.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
        ORDER BY x.knowledge_commit_ordinal
    LOOP
        IF (k.knowledge_commit_ordinal=coalesce(prior.knowledge_commit_ordinal+1,0) AND isfinite(k.created_at)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF k.knowledge_commit_ordinal=0 THEN
            IF num_nonnulls(k.prior_knowledge_commit_ordinal,k.prior_knowledge_manifest_root_sha256,
                  k.prior_knowledge_commit_sha256,k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)<>0 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            root_sha:=encode(sha256(dayu_platform.knowledge_settlement_genesis_root_preimage_v1(scope)),'hex');
            commit_sha:=encode(sha256(dayu_platform.knowledge_settlement_genesis_commit_preimage_v1(scope)),'hex');
        ELSE
            SELECT x.* INTO STRICT e FROM dayu_platform.shadow_settlement_obligation_events x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.knowledge_commit_ordinal,x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256,
                   x.obligation_id,x.event_ordinal,x.event_sha256)
                =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
                  k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
                  k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256);
            IF ROW(k.prior_knowledge_commit_ordinal,k.prior_knowledge_manifest_root_sha256,k.prior_knowledge_commit_sha256)
               IS DISTINCT FROM ROW(prior.knowledge_commit_ordinal,prior.knowledge_manifest_root_sha256,prior.knowledge_commit_sha256)
               OR e.event_sha256::text IS DISTINCT FROM encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex')
               OR e.created_at IS DISTINCT FROM k.created_at THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            root_sha:=encode(sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(scope,prior,e)),'hex');
            commit_sha:=encode(sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(scope,prior,e)),'hex');
        END IF;
        IF ROW(k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256) IS DISTINCT FROM ROW(root_sha,commit_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        prior:=k;
    END LOOP;
    IF prior IS DISTINCT FROM p_cut THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    -- 双向核对 Q78/Q75，并按同一义务的前驱回执核对每次版本。业务时间不参与截点选取。
    IF EXISTS (
        SELECT 1
        FROM dayu_platform.shadow_settlement_obligation_events x
        LEFT JOIN dayu_platform.settlement_knowledge_commits lc
          ON (lc.tenant_id,lc.experiment_id,lc.experiment_version,lc.experiment_config_sha256,
              lc.knowledge_commit_ordinal,lc.knowledge_manifest_root_sha256,lc.knowledge_commit_sha256,
              lc.obligation_id,lc.obligation_event_ordinal,lc.obligation_event_sha256)
            =(x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
              x.knowledge_commit_ordinal,x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256,
              x.obligation_id,x.event_ordinal,x.event_sha256)
        LEFT JOIN dayu_platform.shadow_settlement_obligation_events p
          ON (p.tenant_id,p.obligation_id,p.event_ordinal)=(x.tenant_id,x.obligation_id,x.event_ordinal-1)
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
            =(scope.tenant_id,scope.experiment_id,scope.experiment_version,scope.experiment_config_sha256)
          AND x.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
          AND (lc.tenant_id IS NULL OR CASE WHEN x.event_ordinal=0 THEN
              ROW(x.event_kind,x.new_row_version,x.continuation_generation,x.new_enqueue_state,x.new_economic_state)
                IS DISTINCT FROM ROW('CREATED',0::bigint,0::bigint,'PENDING','PENDING_T1')
              OR num_nonnulls(x.prior_event_ordinal,x.prior_event_sha256,x.prior_row_version,
                             x.prior_continuation_sha256,x.prior_enqueue_state,x.prior_economic_state)<>0
          ELSE
              p.tenant_id IS NULL OR x.event_kind='CREATED' OR p.knowledge_commit_ordinal>=x.knowledge_commit_ordinal
              OR (p.experiment_id,p.experiment_version,p.experiment_config_sha256)
                  IS DISTINCT FROM (x.experiment_id,x.experiment_version,x.experiment_config_sha256)
              OR ROW(x.prior_event_ordinal,x.prior_event_sha256,x.prior_row_version,x.prior_continuation_sha256,
                     x.prior_enqueue_state,x.prior_economic_state,x.new_row_version::numeric)
                  IS DISTINCT FROM ROW(p.event_ordinal,p.event_sha256,p.new_row_version,p.new_continuation_sha256,
                     p.new_enqueue_state,p.new_economic_state,p.new_row_version::numeric+1)
          END)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY
        SELECT latest.event,(latest.event).new_economic_state IN ('PENDING_T1','DUE','FAILED_CLOSED'),common.snapshot_state
        FROM (
            SELECT DISTINCT ON (x.obligation_id) x AS event,x.obligation_id
            FROM dayu_platform.shadow_settlement_obligation_events x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
                =(scope.tenant_id,scope.experiment_id,scope.experiment_version,scope.experiment_config_sha256)
              AND x.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
            ORDER BY x.obligation_id,x.knowledge_commit_ordinal DESC
        ) latest
        ORDER BY latest.obligation_id;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._capture_brief_settlement_cut_v1(p_common dayu_platform.common_outcome_snapshots)
RETURNS dayu_platform.settlement_knowledge_commits
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    locked dayu_platform.settlement_knowledge_heads%ROWTYPE;
    cut dayu_platform.settlement_knowledge_commits%ROWTYPE;
    invalid constant text:='SETTLEMENT_OBLIGATION_EVENT_GAP';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND p.state='SEALED' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version) IN (('CUT_SEALED',1),('SEALED',2))
      AND s.cost_set_state='SEALED' AND isfinite(s.cut_sealed_at) FOR UPDATE;
    IF common IS DISTINCT FROM p_common THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    locked:=dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
        common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256);
    SELECT k.* INTO STRICT cut FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(locked.tenant_id,locked.experiment_id,locked.experiment_version,locked.experiment_config_sha256,
          locked.head_knowledge_commit_ordinal,locked.head_knowledge_manifest_root_sha256,locked.head_knowledge_commit_sha256);
    -- 首次观察检查反向 Q21 普查；重放旧截点不读取当前 Q21 投影。
    IF EXISTS (
        WITH bounded AS MATERIALIZED (
            SELECT (r.obligation_event).obligation_id AS obligation_id
            FROM dayu_platform._read_brief_settlement_cut_v1(common,cut) r
        ), physical AS MATERIALIZED (
            SELECT x.obligation_id FROM dayu_platform.shadow_settlement_obligations x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
                =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
        )
        SELECT * FROM physical FULL JOIN bounded USING (obligation_id)
        WHERE physical.obligation_id IS NULL OR bounded.obligation_id IS NULL
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN cut;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_settlement_cut_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._capture_brief_settlement_cut_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_settlement_cut_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits),
    dayu_platform._capture_brief_settlement_cut_v1(dayu_platform.common_outcome_snapshots)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- PostgreSQL 要求行锁角色具备单列 UPDATE 权限；本入口只读。
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,state), UPDATE (row_version)
    ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
