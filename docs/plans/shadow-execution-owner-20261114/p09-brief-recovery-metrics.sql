-- P09 恢复观测候选。只有原生留存 V2 Q68/Q72 与其完整 Q78 前缀是输入。
-- 以下两个私有纯函数只计算标量，不授予终态时钟或历史来源权威。
CREATE FUNCTION dayu_platform._brief_p09_recovery_member_v1(
    p_start timestamptz,p_end timestamptz,p_observed_at timestamptz,p_available_at timestamptz,
    p_deadline_at timestamptz,p_slo_us bigint,p_latest_state text,p_first_terminal_state text,
    p_first_terminal_at timestamptz
) RETURNS TABLE(in_epoch boolean,is_open boolean,age_us bigint,overdue boolean,matured boolean,
    successful boolean,first_terminal_age_us bigint)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    expired boolean;
    invalid constant text:='BRIEF_P09_RECOVERY_METRICS_INVALID';
BEGIN
    IF (isfinite(p_start) AND isfinite(p_end) AND p_start<p_end AND isfinite(p_observed_at)
        AND isfinite(p_available_at) AND isfinite(p_deadline_at) AND p_available_at<p_deadline_at
        AND p_slo_us>=0 AND p_latest_state IN ('PENDING_T1','DUE','SETTLED','REVERSED','FAILED_CLOSED')
        AND ((p_first_terminal_state IS NULL AND p_first_terminal_at IS NULL
              AND p_latest_state IN ('PENDING_T1','DUE'))
          OR (p_first_terminal_state IN ('SETTLED','REVERSED','FAILED_CLOSED')
              AND isfinite(p_first_terminal_at) AND p_first_terminal_at<=p_observed_at
              AND p_latest_state IN ('SETTLED','REVERSED','FAILED_CLOSED')))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    in_epoch:=p_start<=p_available_at AND p_available_at<p_end;
    is_open:=p_latest_state NOT IN ('SETTLED','REVERSED');
    age_us:=greatest(0,extract(epoch FROM p_observed_at-p_available_at)*1000000)::bigint;
    expired:=age_us>p_slo_us OR p_observed_at>=p_deadline_at;
    overdue:=is_open AND expired;
    matured:=in_epoch AND (p_first_terminal_state IS NOT NULL OR expired);
    IF p_first_terminal_state IS NOT NULL THEN
        first_terminal_age_us:=greatest(0,extract(epoch FROM p_first_terminal_at-p_available_at)*1000000)::bigint;
    END IF;
    successful:=matured AND coalesce(p_first_terminal_state IN ('SETTLED','REVERSED')
        AND first_terminal_age_us<=p_slo_us AND p_first_terminal_at<p_deadline_at,false);
    RETURN NEXT;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._brief_p09_recovery_rate_v1(
    p_expected bigint,p_matured bigint,p_successful bigint,p_min_matured bigint,p_min_rate bigint
) RETURNS TABLE(success_rate_ppm bigint,minimum_matured_met boolean,minimum_success_rate_met boolean,
    recovery_slo_met boolean)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF (0<=p_successful AND p_successful<=p_matured AND p_matured<=p_expected
        AND p_min_matured>=0 AND p_min_rate BETWEEN 0 AND 1000000) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_P09_RECOVERY_METRICS_INVALID';
    END IF;
    IF p_expected=0 THEN
        recovery_slo_met:=true;
    ELSE
        minimum_matured_met:=p_matured>=p_min_matured;
        IF p_matured>0 THEN
            success_rate_ppm:=div(p_successful::numeric*1000000,p_matured::numeric)::bigint;
        END IF;
        minimum_success_rate_met:=coalesce(success_rate_ppm>=p_min_rate,false);
        recovery_slo_met:=minimum_matured_met AND minimum_success_rate_met;
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform._read_brief_p09_recovery_metrics_v1(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character
) RETURNS TABLE(expected_count bigint,matured_count bigint,successful_count bigint,success_rate_ppm bigint,
    minimum_matured_met boolean,minimum_success_rate_met boolean,recovery_slo_met boolean,
    open_continuation_overdue boolean,epoch_duration_us bigint,minimum_epoch_duration_met boolean,
    evidence_bytes bytea,evidence_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    physical dayu_platform.human_decision_brief_input_items[];
    plan record;
    policy record;
    recovery jsonb;
    minimum_epoch_us bigint;
    minimum_window_seconds bigint;
    required_epoch_us numeric;
    slo_us bigint;
    min_matured bigint;
    min_rate bigint;
    total_count bigint;
    open_count bigint;
    source_mismatch boolean;
    members jsonb;
    invalid constant text:='BRIEF_P09_RECOVERY_METRICS_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
         =(p_tenant,p_input,p_version,p_hash)
      AND (b.state,b.row_version,b.brief_input_version)=('SEALED',1,2);
    -- 留存计划完成容量、全前缀及同版终态时钟权威验证。
    SELECT * INTO STRICT plan FROM dayu_platform._prepare_brief_input_v2(
        p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
        brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256);
    SELECT array_agg(i ORDER BY i.input_item_ordinal) INTO physical
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)=(p_tenant,p_input,p_version);
    IF plan.replayed IS NOT TRUE OR plan.planned IS DISTINCT FROM brief
       OR physical IS DISTINCT FROM plan.items THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT s.* INTO STRICT common
    FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256);
    SELECT e.minimum_window_seconds INTO STRICT minimum_window_seconds FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256,e.horizon_id)
        =(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
          common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,common.horizon_id);
    SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256);
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    recovery:=policy.brief_policy_body->'recovery';
    slo_us:=(recovery->>'recovery_slo_us')::bigint;
    min_matured:=(recovery->>'minimum_matured_observation_count')::bigint;
    min_rate:=(recovery->>'minimum_success_ppm')::bigint;
    minimum_epoch_us:=(policy.brief_policy_body->>'minimum_epoch_duration_us')::bigint;
    IF (minimum_epoch_us>0 AND minimum_window_seconds>0 AND slo_us>=0
        AND min_matured>=0 AND min_rate BETWEEN 0 AND 1000000
        AND isfinite(common.return_observation_start_at) AND isfinite(common.return_observation_end_at)
        AND common.return_observation_start_at<common.return_observation_end_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    epoch_duration_us:=(extract(epoch FROM common.return_observation_end_at-common.return_observation_start_at)
        *1000000)::bigint;
    required_epoch_us:=greatest(minimum_epoch_us::numeric,minimum_window_seconds::numeric*1000000);
    minimum_epoch_duration_met:=epoch_duration_us>=required_epoch_us;

    WITH histories AS MATERIALIZED (
        SELECT h.* FROM dayu_platform._read_brief_settlement_recovery_prefix_v1(common,settlement) h
    ), open_items AS MATERIALIZED (
        SELECT i.* FROM unnest(physical) i WHERE i.source_kind='OPEN_CONTINUATION'
    )
    SELECT count(*),count(*) FILTER (WHERE m.in_epoch),count(*) FILTER (WHERE m.matured),
        count(*) FILTER (WHERE m.successful),count(*) FILTER (WHERE m.is_open),coalesce(bool_or(m.overdue),false),
        count(*)<>count(DISTINCT (h.created_event).obligation_id) OR coalesce(bool_or(
            m.is_open IS DISTINCT FROM (i.oc_obligation_id IS NOT NULL)
            OR (m.is_open AND ROW(i.oc_obligation_event_ordinal,i.oc_obligation_event_sha256,i.oc_observed_as_of_at,
                                  i.oc_age_us,i.oc_recovery_slo_us,i.oc_overdue) IS DISTINCT FROM
                ROW((h.latest_event).event_ordinal,(h.latest_event).event_sha256,
                    brief.settlement_observation_cutoff_at,m.age_us,slo_us,m.overdue))),false),
        coalesce(jsonb_agg(jsonb_build_object(
            'obligation_id',(h.created_event).obligation_id,'event_count',h.event_count,
            'original_available_at',dayu_platform.knowledge_timestamp_json_v1(
                (h.created_event).original_available_at)::jsonb,
            'deadline_at',dayu_platform.knowledge_timestamp_json_v1((h.created_event).deadline_at)::jsonb,
            'created_event_sha256',(h.created_event).event_sha256,
            'first_terminal_event_sha256',(h.first_terminal_event).event_sha256,
            'first_terminal_event_ordinal',(h.first_terminal_event).event_ordinal,
            'first_terminal_state',(h.first_terminal_event).new_economic_state,
            'first_terminal_at',CASE WHEN (h.first_terminal_event).event_ordinal IS NOT NULL
                THEN dayu_platform.knowledge_timestamp_json_v1((h.first_terminal_event).business_effective_at)::jsonb END,
            'latest_event_sha256',(h.latest_event).event_sha256,'latest_event_ordinal',(h.latest_event).event_ordinal,
            'latest_state',(h.latest_event).new_economic_state,
            'open_input_item_sha256',i.input_item_sha256,'metrics',to_jsonb(m))
            ORDER BY (h.created_event).obligation_id),'[]'::jsonb)
    INTO total_count,expected_count,matured_count,successful_count,open_count,open_continuation_overdue,
        source_mismatch,members
    FROM histories h
    CROSS JOIN LATERAL dayu_platform._brief_p09_recovery_member_v1(
        common.return_observation_start_at,common.return_observation_end_at,brief.settlement_observation_cutoff_at,
        (h.created_event).original_available_at,(h.created_event).deadline_at,slo_us,
        (h.latest_event).new_economic_state,(h.first_terminal_event).new_economic_state,
        (h.first_terminal_event).business_effective_at) m
    LEFT JOIN open_items i ON i.oc_obligation_id=(h.created_event).obligation_id;
    IF source_mismatch OR open_count IS DISTINCT FROM brief.open_continuation_item_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT success_rate_ppm,minimum_matured_met,minimum_success_rate_met,recovery_slo_met
    FROM dayu_platform._brief_p09_recovery_rate_v1(expected_count,matured_count,successful_count,min_matured,min_rate) r;

    evidence_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.brief-p09-recovery-metrics','schema_version',1,
        'scope',json_build_object('tenant_id',p_tenant,'experiment_id',brief.experiment_id,
            'experiment_version',brief.experiment_version,'experiment_config_sha256',brief.experiment_config_sha256,
            'outcome_snapshot_id',brief.outcome_snapshot_id,'outcome_snapshot_version',brief.outcome_snapshot_version,
            'outcome_snapshot_sha256',brief.outcome_snapshot_sha256),
        'brief_input',json_build_object('brief_input_id',p_input,'brief_input_version',p_version,'brief_input_sha256',p_hash,
            'item_manifest_root_sha256',brief.item_manifest_root_sha256,
            'last_observed_event_manifest_root_sha256',brief.last_observed_event_manifest_root_sha256),
        'settlement_cut',json_build_object('knowledge_commit_ordinal',brief.knowledge_commit_ordinal,
            'knowledge_manifest_root_sha256',brief.knowledge_manifest_root_sha256,
            'knowledge_commit_sha256',brief.knowledge_commit_sha256),
        'policy',json_build_object('policy_snapshot_id',common.policy_snapshot_id,
            'policy_snapshot_version',common.policy_snapshot_version,'policy_snapshot_sha256',common.policy_snapshot_sha256,
            'policy_bytes_sha256',policy.policy_bytes_sha256,'brief_policy_version',common.brief_policy_version,
            'brief_policy_sha256',policy.brief_policy_sha256,'limits',recovery,
            'brief_minimum_epoch_duration_us',minimum_epoch_us,'experiment_minimum_window_seconds',minimum_window_seconds),
        'observation_at',dayu_platform.knowledge_timestamp_json_v1(brief.settlement_observation_cutoff_at)::json,
        'epoch_start_at',dayu_platform.knowledge_timestamp_json_v1(common.return_observation_start_at)::json,
        'epoch_end_at',dayu_platform.knowledge_timestamp_json_v1(common.return_observation_end_at)::json,
        'epoch_duration_us',epoch_duration_us,'minimum_epoch_duration_met',minimum_epoch_duration_met,
        'expected_count',expected_count,'matured_count',matured_count,'successful_count',successful_count,
        'success_rate_ppm',success_rate_ppm,'minimum_matured_met',minimum_matured_met,
        'minimum_success_rate_met',minimum_success_rate_met,'recovery_slo_met',recovery_slo_met,
        'open_continuation_overdue',open_continuation_overdue,'complete_obligation_count',total_count,
        'members',members),1);
    evidence_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1',evidence_bytes);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._brief_p09_recovery_member_v1(
    timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,bigint,text,text,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._brief_p09_recovery_rate_v1(bigint,bigint,bigint,bigint,bigint)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_p09_recovery_metrics_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._brief_p09_recovery_member_v1(
    timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,bigint,text,text,timestamptz),
    dayu_platform._brief_p09_recovery_rate_v1(bigint,bigint,bigint,bigint,bigint),
    dayu_platform._read_brief_p09_recovery_metrics_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
