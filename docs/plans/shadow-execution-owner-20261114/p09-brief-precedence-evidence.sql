-- E02 优先级和已封存 Q68 的来源核对。例程为原生简报所有者私有。
CREATE FUNCTION dayu_platform._select_p09_brief_precedence_v1(
    p_pause boolean,p_overdue boolean,p_sample boolean,p_epoch boolean,p_recovery boolean,p_promotion boolean
) RETURNS TABLE(precedence_ordinal integer,condition_code text,matched boolean,verdict text)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF num_nulls(p_pause,p_overdue,p_sample,p_epoch,p_recovery,p_promotion)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='22004',MESSAGE='P09_PRECEDENCE_FACT_MISSING';
    END IF;
    RETURN QUERY
    WITH conditions(ord,code,met,result) AS (
        VALUES
            (0,'PAUSE_SAFETY_OR_INTEGRITY',p_pause,'PAUSE_AND_INVESTIGATE'),
            (1,'CONTINUE_OPEN_OR_SAMPLE',p_overdue OR NOT (p_sample AND p_epoch AND p_recovery),'CONTINUE_SHADOW'),
            (2,'CONTINUE_PROMOTION_NOT_MET',NOT p_promotion,'CONTINUE_SHADOW'),
            (3,'PROMOTE_ALL_MET',true,'PROMOTE_MORE_SHADOW')
    ), first_match AS (
        SELECT min(c.ord) AS ord FROM conditions c WHERE c.met
    )
    SELECT c.ord,c.code,c.met,CASE WHEN c.ord=f.ord THEN c.result END
    FROM conditions c CROSS JOIN first_match f
    WHERE c.ord<=f.ord ORDER BY c.ord;
END;
$body$;

CREATE FUNCTION dayu_platform._read_p09_brief_precedence_evidence_v1(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS TABLE(facts jsonb,precedence_prefix jsonb,witnesses jsonb)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    source_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    policy record;
    gate record;
    recovery record;
    reading record;
    item_witnesses jsonb;
    rule_witnesses jsonb:='[]';
    rule_count integer:=0;
    safety_pause boolean;
    billing_pause boolean;
    billing_promotion_unmet boolean;
    stop_rule_unmet boolean:=false;
    promotion_rule_unmet boolean:=false;
    minimum_sample bigint;
    sample_met boolean;
    promotion_met boolean;
    invalid constant text:='P09_PRECEDENCE_EVIDENCE_INVALID';
BEGIN
    -- 重放原 Q68 计划并复验完整 Q72、Q78、Q81 与结算恢复指标。
    SELECT r.* INTO STRICT recovery FROM dayu_platform._read_brief_p09_recovery_metrics_v1(p_tenant,p_input,p_version,p_hash) r;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=(p_tenant,p_input,p_version,p_hash);
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256);
    SELECT p.* INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common) p;
    SELECT g.* INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common) g;
    IF (gate.gate_code='LEDGER_CUT_REPLAY_EXACT' AND gate.profile_code='NATIVE_LEDGER_PREFIX_V1'
        AND gate.profile_version=1 AND gate.evidence_sha256 IS NOT NULL
        AND policy.brief_policy_body->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
        AND policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb
        AND brief.billing_limitation_mode IN ('REQUIRE_ACTUAL_ALWAYS','REQUIRE_ACTUAL_FOR_PROMOTION',
                                             'ALLOW_ESTIMATE_ONLY_WITH_DISCLOSURE')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_PRECEDENCE_AUTHORITY_UNAVAILABLE';
    END IF;

    SELECT count(*) FILTER (WHERE i.source_kind='SAFETY_INCIDENT')>0,
           coalesce(bool_or(i.bs_billing_status='CONFLICT' OR (brief.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
             AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED')))
               FILTER (WHERE i.source_kind='BILLING_STATUS'),false),
           coalesce(bool_or(brief.billing_limitation_mode='REQUIRE_ACTUAL_FOR_PROMOTION'
             AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED'))
               FILTER (WHERE i.source_kind='BILLING_STATUS'),false),
           coalesce(jsonb_agg(jsonb_build_object('source_kind',i.source_kind,'input_item_ordinal',i.input_item_ordinal,
               'input_item_sha256',i.input_item_sha256,'source_sha256',i.source_sha256,
               'effective_basis',i.bs_effective_cost_basis,'billing_status',i.bs_billing_status,
               'overdue',i.oc_overdue) ORDER BY i.input_item_ordinal),'[]'::jsonb)
    INTO safety_pause,billing_pause,billing_promotion_unmet,item_witnesses
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)=(p_tenant,p_input,p_version,p_hash)
      AND i.source_kind IN ('SAFETY_INCIDENT','BILLING_STATUS','OPEN_CONTINUATION');

    -- 原阈值读取器只接受已绑定的成本和组合度量。未知或缺失来源关闭整条分支。
    FOR reading IN SELECT r.* FROM dayu_platform._read_brief_threshold_observations_v1(common) r ORDER BY r.rule_ordinal LOOP
        IF reading.rule_ordinal IS DISTINCT FROM rule_count OR (reading.purpose IN ('STOP','PROMOTION')) IS NOT TRUE
           OR reading.requirement_met IS NULL OR reading.pause_required IS DISTINCT FROM
              (reading.purpose='STOP' AND NOT reading.requirement_met) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT i.* INTO STRICT source_item FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind,i.source_sha256)
            =(p_tenant,p_input,p_version,p_hash,reading.source_kind,reading.source_sha256);
        rule_witnesses:=rule_witnesses||jsonb_build_array(jsonb_build_object(
            'rule_ordinal',reading.rule_ordinal,'threshold_code',reading.threshold_code,'purpose',reading.purpose,
            'requirement_met',reading.requirement_met,'input_item_ordinal',source_item.input_item_ordinal,
            'input_item_sha256',source_item.input_item_sha256,'source_kind',source_item.source_kind,
            'source_sha256',source_item.source_sha256,
            'observed',dayu_platform.parse_pg_retained_canonical_document_v1(reading.observed_value_bytes),
            'threshold',dayu_platform.parse_pg_retained_canonical_document_v1(reading.threshold_value_bytes)));
        stop_rule_unmet:=stop_rule_unmet OR reading.pause_required;
        promotion_rule_unmet:=promotion_rule_unmet OR (reading.purpose='PROMOTION' AND NOT reading.requirement_met);
        rule_count:=rule_count+1;
    END LOOP;
    minimum_sample:=(policy.brief_policy_body->>'minimum_materialized_unit_count')::bigint;
    IF rule_count IS DISTINCT FROM jsonb_array_length(policy.brief_policy_body->'threshold_rules')
       OR (minimum_sample>0 AND common.materialized_unit_count>=0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    sample_met:=common.materialized_unit_count>=minimum_sample;
    promotion_met:=NOT (billing_promotion_unmet OR promotion_rule_unmet);
    facts:=jsonb_build_object('pause_triggered',safety_pause OR billing_pause OR stop_rule_unmet,
        'open_continuation_overdue',recovery.open_continuation_overdue,'minimum_sample_met',sample_met,
        'minimum_epoch_duration_met',recovery.minimum_epoch_duration_met,'recovery_slo_met',recovery.recovery_slo_met,
        'promotion_thresholds_met',promotion_met);
    SELECT jsonb_agg(to_jsonb(s) ORDER BY s.precedence_ordinal) INTO STRICT precedence_prefix
    FROM dayu_platform._select_p09_brief_precedence_v1(safety_pause OR billing_pause OR stop_rule_unmet,
        recovery.open_continuation_overdue,sample_met,recovery.minimum_epoch_duration_met,recovery.recovery_slo_met,promotion_met) s;
    witnesses:=jsonb_build_object('brief_input_sha256',brief.brief_input_sha256,'item_manifest_root_sha256',brief.item_manifest_root_sha256,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'policy_bytes_sha256',policy.policy_bytes_sha256,
        'recovery_evidence_sha256',recovery.evidence_sha256,'billing_limitation_mode',brief.billing_limitation_mode,
        'materialized_unit_count',common.materialized_unit_count,'minimum_materialized_unit_count',minimum_sample,
        'items',item_witnesses,'threshold_rules',rule_witnesses);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._select_p09_brief_precedence_v1(boolean,boolean,boolean,boolean,boolean,boolean)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_p09_brief_precedence_evidence_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._select_p09_brief_precedence_v1(boolean,boolean,boolean,boolean,boolean,boolean),
    dayu_platform._read_p09_brief_precedence_evidence_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
