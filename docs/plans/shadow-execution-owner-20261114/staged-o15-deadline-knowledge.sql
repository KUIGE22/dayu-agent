-- 确认且未领取的初代 Q0 BUY 失败边。外层持有原锁，先封存同事务 O02 见证。
-- 此私有写入器只推进 Q75/Q78 与 Q21/Q79。完整 Q48/O28 收敛由外层事务完成。
CREATE FUNCTION dayu_platform._append_o15_deadline_knowledge_v1(
    p_old dayu_platform.shadow_settlement_obligations,
    p_previous dayu_platform.shadow_settlement_obligation_events,
    p_observed_at timestamptz,p_witness_id uuid,p_witness_content_sha256 character
) RETURNS TABLE(
    obligation_after dayu_platform.shadow_settlement_obligations,
    event_after dayu_platform.shadow_settlement_obligation_events,
    commit_after dayu_platform.settlement_knowledge_commits,
    head_after dayu_platform.settlement_knowledge_heads
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    previous dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    kh dayu_platform.settlement_knowledge_heads%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    expected_ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    expected_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    expected_commit dayu_platform.settlement_knowledge_commits%ROWTYPE;
    expected_head dayu_platform.settlement_knowledge_heads%ROWTYPE;
    plan record;
    invalid constant text:='O15_DEADLINE_KNOWLEDGE_SOURCE_INVALID';
    retry constant text:='O15_DEADLINE_KNOWLEDGE_RETRY';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_old.tenant_id);
    IF (p_old.obligation_id IS NOT NULL AND p_old.arm_code='Q0'
        AND (p_old.enqueue_state,p_old.continuation_generation,p_old.row_version,p_old.economic_state)
            =('CONFIRMED',0,1,'PENDING_T1')
        AND p_old.closed_at IS NULL AND p_witness_id IS NOT NULL
        AND p_witness_content_sha256::text COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 原确认锁取得 Q48→Q79→Q21，并对该 Q79 重放完整知识前缀。
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_old.tenant_id,p_old.obligation_id);
    IF ob IS DISTINCT FROM p_old THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry;
    END IF;
    SELECT e.* INTO STRICT previous FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id)=(ob.tenant_id,ob.obligation_id)
    ORDER BY e.event_ordinal DESC LIMIT 1 FOR UPDATE OF e;
    IF previous IS DISTINCT FROM p_previous THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry;
    END IF;
    SELECT h.* INTO STRICT kh FROM dayu_platform.settlement_knowledge_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    SELECT k.* INTO STRICT prior FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,kh.head_knowledge_commit_ordinal,
          kh.head_knowledge_manifest_root_sha256,kh.head_knowledge_commit_sha256);
    IF ((previous.event_ordinal,previous.event_kind)=(1,'ENQUEUE_CONFIRMED')
        AND kh.row_version=kh.head_knowledge_commit_ordinal
        AND previous.knowledge_commit_ordinal<=prior.knowledge_commit_ordinal
        AND isfinite(kh.updated_at) AND isfinite(prior.created_at) AND isfinite(p_observed_at)
        AND p_observed_at>=greatest(kh.updated_at,prior.created_at)
        AND EXISTS (
            SELECT 1 FROM dayu_platform.settlement_knowledge_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.obligation_id,
                   k.obligation_event_ordinal,k.obligation_event_sha256,k.knowledge_commit_ordinal,
                   k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.created_at)
                =(previous.tenant_id,previous.experiment_id,previous.experiment_version,
                  previous.experiment_config_sha256,previous.obligation_id,previous.event_ordinal,
                  previous.event_sha256,previous.knowledge_commit_ordinal,
                  previous.knowledge_manifest_root_sha256,previous.knowledge_commit_sha256,previous.created_at)
        )) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF kh.row_version=9223372036854775807 OR prior.knowledge_commit_ordinal=9223372036854775807 THEN
        RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='SETTLEMENT_EVENT_ORDINAL_OVERFLOW';
    END IF;

    SELECT p.* INTO STRICT plan FROM dayu_platform._plan_o15_deadline_values_v1(ob,previous,p_observed_at) p;
    expected_ob:=plan.planned_obligation;
    expected_event:=plan.planned_event;
    PERFORM dayu_platform._assert_o02_deadline_witness_v1(ob.tenant_id,ob.obligation_id,expected_event.event_ordinal,
        p_observed_at,p_witness_id,p_witness_content_sha256);

    expected_commit:=ROW(kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,
        prior.knowledge_commit_ordinal+1,prior.knowledge_commit_ordinal,prior.knowledge_manifest_root_sha256,
        prior.knowledge_commit_sha256,expected_event.obligation_id,expected_event.event_ordinal,expected_event.event_sha256,
        encode(sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(kh,prior,expected_event)),'hex'),
        encode(sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(kh,prior,expected_event)),'hex'),
        p_observed_at)::dayu_platform.settlement_knowledge_commits;
    expected_event.knowledge_commit_ordinal:=expected_commit.knowledge_commit_ordinal;
    expected_event.knowledge_manifest_root_sha256:=expected_commit.knowledge_manifest_root_sha256;
    expected_event.knowledge_commit_sha256:=expected_commit.knowledge_commit_sha256;
    expected_head:=kh;
    expected_head.head_knowledge_commit_ordinal:=expected_commit.knowledge_commit_ordinal;
    expected_head.head_knowledge_manifest_root_sha256:=expected_commit.knowledge_manifest_root_sha256;
    expected_head.head_knowledge_commit_sha256:=expected_commit.knowledge_commit_sha256;
    expected_head.row_version:=kh.row_version+1;
    expected_head.updated_at:=p_observed_at;

    INSERT INTO dayu_platform.settlement_knowledge_commits AS k SELECT (expected_commit).*
    RETURNING k.* INTO STRICT commit_after;
    INSERT INTO dayu_platform.shadow_settlement_obligation_events AS e SELECT (expected_event).*
    RETURNING e.* INTO STRICT event_after;
    IF commit_after IS DISTINCT FROM expected_commit OR event_after IS DISTINCT FROM expected_event THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    UPDATE dayu_platform.shadow_settlement_obligations o
    SET economic_state=expected_ob.economic_state,row_version=expected_ob.row_version,
        closed_at=expected_ob.closed_at,continuation_sha256=expected_ob.continuation_sha256
    WHERE (o.tenant_id,o.obligation_id)=(ob.tenant_id,ob.obligation_id) AND o IS NOT DISTINCT FROM ob
    RETURNING o.* INTO obligation_after;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry; END IF;
    IF obligation_after IS DISTINCT FROM expected_ob THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    UPDATE dayu_platform.settlement_knowledge_heads h
    SET head_knowledge_commit_ordinal=expected_head.head_knowledge_commit_ordinal,
        head_knowledge_manifest_root_sha256=expected_head.head_knowledge_manifest_root_sha256,
        head_knowledge_commit_sha256=expected_head.head_knowledge_commit_sha256,
        row_version=expected_head.row_version,updated_at=expected_head.updated_at
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256) AND h IS NOT DISTINCT FROM kh
    RETURNING h.* INTO head_after;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry; END IF;
    IF head_after IS DISTINCT FROM expected_head THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(
        ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry;
END;
$body$;

ALTER FUNCTION dayu_platform._append_o15_deadline_knowledge_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,timestamptz,uuid,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._append_o15_deadline_knowledge_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,timestamptz,uuid,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
