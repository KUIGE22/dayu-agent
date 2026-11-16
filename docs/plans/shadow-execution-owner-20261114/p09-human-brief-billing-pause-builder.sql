-- 已封存 Q72 的账单优先级。构建器另行重放全部原生输入。
CREATE FUNCTION dayu_platform._p09_first_billing_pause_v6(p_input dayu_platform.human_decision_brief_inputs)
RETURNS TABLE(billing_item dayu_platform.human_decision_brief_input_items,predicate text)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT i,CASE WHEN i.bs_billing_status='CONFLICT' THEN 'BILLING_CONFLICT'
                  ELSE 'BILLING_ACTUAL_ALWAYS' END
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'BILLING_STATUS')
      AND (i.bs_billing_status='CONFLICT' OR (p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
             AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED')))
    ORDER BY CASE WHEN i.bs_billing_status='CONFLICT' THEN 0 ELSE 1 END,i.input_item_ordinal
    LIMIT 1
$body$;

ALTER FUNCTION dayu_platform._p09_first_billing_pause_v6(dayu_platform.human_decision_brief_inputs)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_first_billing_pause_v6(dayu_platform.human_decision_brief_inputs)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;

-- 仅在安装时从已核对的 V5 生成另一主体。两个版本各自保留发布权限、审核和摘要。
DO $install$
DECLARE
    source pg_proc%ROWTYPE;
    target text;
    fragment record;
    invalid constant text:='P09_BILLING_PAUSE_BUILDER_PREDECESSOR_REQUIRED';
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none'
       OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT source FROM pg_proc WHERE oid=to_regprocedure(
        'dayu_platform._build_p09_recovery_brief_v5(dayu_platform.human_decision_brief_inputs,timestamptz)');
    IF source.proowner<>'dayu_platform_function_owner'::regrole OR source.prosecdef OR source.provolatile<>'v'
       OR source.prokind<>'f' OR NOT source.proretset OR source.prorettype<>'record'::regtype
       OR source.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
       OR encode(sha256(convert_to(source.prosrc,'UTF8')),'hex')<>'bbfcd7a18fadcf000cf08812e0aaafc12a9df92601cdd4de45c00a3f1005d056'
       OR EXISTS (SELECT 1 FROM aclexplode(coalesce(source.proacl,acldefault('f',source.proowner))) a
                  WHERE a.grantee<>source.proowner)
       OR to_regprocedure(
           'dayu_platform._build_p09_billing_pause_brief_v6(dayu_platform.human_decision_brief_inputs,timestamptz)') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    -- V6 的账单暂停仍使用原先的截点后失败范围。
    target:=source.prosrc;
    FOR fragment IN SELECT * FROM (VALUES
        (1,2,$before$staged_p09_recovery_registry_reviews_v5$before$,$after$staged_p09_billing_pause_registry_reviews_v6$after$),
        (2,1,$before$    policy_item dayu_platform.human_decision_brief_input_items%ROWTYPE;$before$,$after$    billing_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    chosen record;
    primary_predicate text;
    selected_bill jsonb;
    billing_ref jsonb;
    billing_evidence jsonb;
    billing_diagnostics jsonb;$after$),
        (3,1,$before$    recovery_trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
$before$,$after$$after$),
        (4,1,$before$    policy_ref jsonb;
$before$,$after$$after$),
        (5,1,$before$P09_RECOVERY_CONTINUE_OPEN_OR_SAMPLE_V5$before$,$after$P09_RECOVERY_BILLING_PAUSE_V6$after$),
        (6,1,$before$P09_BRIEF_RECOVERY_PROFILE_UNAVAILABLE$before$,$after$P09_BRIEF_BILLING_PAUSE_PROFILE_UNAVAILABLE$after$),
        (7,1,$before$_assert_p09_recovery_profile_v5()$before$,$after$_assert_p09_billing_pause_profile_v6()$after$),
        (8,1,$before$_p09_recovery_registry_manifest_v5()$before$,$after$_p09_billing_pause_registry_manifest_v6()$after$),
        (9,1,$before$DAYU_P09_RECOVERY_REGISTRY_V5$before$,$after$DAYU_P09_BILLING_PAUSE_REGISTRY_V6$after$),
        (10,1,$before$common.experiment_config_sha256,5)$before$,$after$common.experiment_config_sha256,6)$after$),
        (11,1,$before$    SELECT i.* INTO STRICT policy_item FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'POLICY_SNAPSHOT');
$before$,$after$$after$),
        (12,1,$before$    -- 各已发送账单由 Q72 封存计划全量验证。存在强制暂停原因时本发行范围不适用。
    IF EXISTS (SELECT 1 FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
            =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'BILLING_STATUS')
          AND (i.bs_billing_status='CONFLICT' OR (p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
                 AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED')))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

$before$,$after$    -- 归因只使用已通过原 V2 全量重放的账单项。
    SELECT b.* INTO STRICT chosen FROM dayu_platform._p09_first_billing_pause_v6(p_input) b;
    billing_item:=chosen.billing_item;
    primary_predicate:=chosen.predicate;

$after$),
        (13,1,$before$    policy_ref:=jsonb_build_object('input_item_ordinal',policy_item.input_item_ordinal,
        'source_kind',policy_item.source_kind,'input_item_sha256',policy_item.input_item_sha256);
$before$,$after$    billing_ref:=jsonb_build_object('input_item_ordinal',billing_item.input_item_ordinal,
        'source_kind',billing_item.source_kind,'input_item_sha256',billing_item.input_item_sha256,
        'source_sha256',billing_item.source_sha256);
    SELECT b.value INTO STRICT selected_bill FROM jsonb_array_elements(same_cut_evidence->'billing') b(value)
    WHERE (b.value->>'input_item_ordinal')::integer=billing_item.input_item_ordinal
      AND (b.value->>'input_item_sha256',b.value->>'effective_basis',b.value->>'billing_status')
          =(billing_item.input_item_sha256::text,billing_item.bs_effective_cost_basis::text,
            billing_item.bs_billing_status::text);
    billing_evidence:=jsonb_build_object('predicate',primary_predicate,'source',billing_ref,
        'effective_basis',billing_item.bs_effective_cost_basis,'billing_status',billing_item.bs_billing_status,
        'billing_limitation_mode',p_input.billing_limitation_mode,'retained_bill',selected_bill);
    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'input_item_ordinal',i.input_item_ordinal,'input_item_sha256',i.input_item_sha256,
        'billing_conflict',i.bs_billing_status='CONFLICT',
        'billing_actual_always_applies',p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS',
        'actual_matched',(i.bs_effective_cost_basis,i.bs_billing_status) IS NOT DISTINCT FROM ('ACTUAL','MATCHED'))
        ORDER BY i.input_item_ordinal),'[]') INTO billing_diagnostics
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'BILLING_STATUS');
$after$),
        (14,1,$before$        'pause',jsonb_build_object('condition_value',false,'policy_source',policy_ref,
            'incident_commit_ordinal',p_input.incident_commit_ordinal,'safety_incident_item_count',p_input.safety_incident_item_count,
            'billing_status_item_count',p_input.billing_status_item_count,'billing_conflict',false,'billing_actual_always_breach',false,
            'security_audit_receipt_required',false,'threshold_rule_count',0),
$before$,$after$        'pause',jsonb_build_object('condition_value',true,'primary_source',billing_ref,'primary_predicate',primary_predicate,
            'incident_commit_ordinal',p_input.incident_commit_ordinal,'safety_incident_item_count',p_input.safety_incident_item_count,
            'billing_status_item_count',p_input.billing_status_item_count,'billing',billing_diagnostics,
            'security_audit_receipt_required',false,'threshold_rule_count',0),
$after$),
        (15,1,$before$DAYU_P09_RECOVERY_DIAGNOSTICS_V5$before$,$after$DAYU_P09_BILLING_PAUSE_DIAGNOSTICS_V6$after$),
        (16,1,$before$jsonb_build_array(source_input,diagnostics,failure_evidence)$before$,$after$jsonb_build_array(source_input,diagnostics,failure_evidence,billing_evidence)$after$),
        (17,1,$before$    pause_trace.matched:=false;
    pause_trace.created_at:=p_created_at;
    pause_trace.input_item_ordinal:=policy_item.input_item_ordinal;
    pause_trace.input_item_sha256:=policy_item.input_item_sha256;
    pause_trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',0,'condition_code',pause_trace.condition_code,
        'condition_value',false,'primary_source',policy_ref,'primary_predicate',NULL,
        'primary_observed',json_build_object('kind','BOOLEAN','value',false),
        'bounded_diagnostic_root_sha256',diagnostic_root),1);
    pause_trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-threshold','schema_version',1,
        'precedence_ordinal',0,'required_condition_value',true,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',true)),1);
    pause_trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_TRACE_V5',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(pause_trace)-'trace_sha256')));

    recovery_trace:=pause_trace;
    recovery_trace.precedence_ordinal:=1;
    recovery_trace.condition_code:='CONTINUE_OPEN_OR_SAMPLE';
    recovery_trace.matched:=true;
    recovery_trace.created_at:=p_created_at;
    recovery_trace.input_item_ordinal:=failed_item.input_item_ordinal;
    recovery_trace.input_item_sha256:=failed_item.input_item_sha256;
    recovery_trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',1,'condition_code',recovery_trace.condition_code,
        'condition_value',true,'primary_source',failure_ref,'bounded_diagnostic_root_sha256',diagnostic_root,
        'primary_predicate',json_build_object('kind','SYSTEM_RULE','code','OPEN_CONTINUATION_OVERDUE'),
        'primary_observed',json_build_object('kind','BOOLEAN','value',true)),1);
    recovery_trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-threshold','schema_version',1,
        'precedence_ordinal',1,'required_condition_value',true,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',false)),1);
    recovery_trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_TRACE_V5',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(recovery_trace)-'trace_sha256')));
    traces:=ARRAY[pause_trace,recovery_trace];
$before$,$after$    pause_trace.matched:=true;
    pause_trace.created_at:=p_created_at;
    pause_trace.input_item_ordinal:=billing_item.input_item_ordinal;
    pause_trace.input_item_sha256:=billing_item.input_item_sha256;
    pause_trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-billing-pause-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',0,'condition_code',pause_trace.condition_code,
        'condition_value',true,'primary_source',billing_ref,
        'primary_predicate',json_build_object('kind','SYSTEM_RULE','code',primary_predicate),
        'primary_observed',json_build_object('kind','BOOLEAN','value',primary_predicate='BILLING_CONFLICT'),
        'bounded_diagnostic_root_sha256',diagnostic_root),1);
    pause_trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-billing-pause-threshold','schema_version',1,
        'precedence_ordinal',0,'required_condition_value',true,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',primary_predicate='BILLING_ACTUAL_ALWAYS')),1);
    pause_trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_BILLING_PAUSE_TRACE_V6',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(pause_trace)-'trace_sha256')));
    traces:=ARRAY[pause_trace];
$after$),
        (18,1,$before$brief.matched_precedence_ordinal:=recovery_trace.precedence_ordinal;$before$,$after$brief.matched_precedence_ordinal:=pause_trace.precedence_ordinal;$after$),
        (19,1,$before$brief.matched_trace_sha256:=recovery_trace.trace_sha256;$before$,$after$brief.matched_trace_sha256:=pause_trace.trace_sha256;$after$),
        (20,1,$before$brief.verdict:='CONTINUE_SHADOW';$before$,$after$brief.verdict:='PAUSE_AND_INVESTIGATE';$after$),
        (21,1,$before$brief.algorithm_version:=5;$before$,$after$brief.algorithm_version:=6;$after$),
        (22,1,$before$DAYU_P09_RECOVERY_INPUT_V5$before$,$after$DAYU_P09_BILLING_PAUSE_INPUT_V6$after$),
        (23,1,$before$DAYU_P09_RECOVERY_ID_V5$before$,$after$DAYU_P09_BILLING_PAUSE_ID_V6$after$),
        (24,1,$before$'investment.bounded-human-brief','version',5$before$,$after$'investment.bounded-human-brief','version',6$after$),
        (25,1,$before$        'bounded_diagnostic_root_sha256',diagnostic_root,'diagnostics',diagnostics,'traces',trace_manifest,$before$,$after$        'primary_billing_pause',billing_evidence,
        'bounded_diagnostic_root_sha256',diagnostic_root,'diagnostics',diagnostics,'traces',trace_manifest,$after$),
        (26,1,$before$DAYU_P09_RECOVERY_ROW_V5$before$,$after$DAYU_P09_BILLING_PAUSE_ROW_V6$after$),
        (27,1,$before$        AND EXISTS (
            SELECT 1 FROM dayu_platform.unit_outcomes u
            WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                   u.outcome_snapshot_id,u.outcome_snapshot_version,u.outcome_snapshot_sha256,
                   u.arm_id,u.arm_code,u.unit_id,u.unit_version,u.unit_sha256,
                   u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,u.eligible_observation_receipt_sha256)
                =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
                  common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,
                  failed_item.oc_arm_id,failed_item.oc_arm_code,failed_item.oc_unit_id,failed_item.oc_unit_version,
                  failed_item.oc_unit_sha256,failed_item.oc_checkpoint_observation_receipt_id,
                  failed_item.oc_checkpoint_observation_receipt_version,failed_item.oc_checkpoint_observation_receipt_sha256)
              AND CASE WHEN common.as_of_at<failed_item.oc_business_effective_at THEN
                  (u.itt_state,u.missing_reason,u.eligible_observed_checkpoint_state)
                    =('OUTCOME_MISSING','SETTLEMENT_PENDING_AT_CUT','SETTLEMENT_DELEGATED')
              ELSE
                  (u.itt_state,u.missing_reason,u.eligible_observed_checkpoint_state)
                    =('EXECUTION_FAILED','SETTLEMENT_DEADLINE_EXCEEDED','FAILED_CLOSED')
              END
        )$before$,$after$        AND common.as_of_at<failed_item.oc_business_effective_at$after$)
    ) e(ordinal,expected,old_text,new_text) ORDER BY e.ordinal LOOP
        IF length(target)-length(replace(target,fragment.old_text,''))<>fragment.expected*length(fragment.old_text) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        target:=replace(target,fragment.old_text,fragment.new_text);
    END LOOP;
    IF encode(sha256(convert_to(target,'UTF8')),'hex')<>
        'f31980f8140f04f8c76c9db6c2add250ab119f08e92428440ee8d1fe605ba29c' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(replace(pg_get_functiondef(source.oid),source.prosrc,target),
        'dayu_platform._build_p09_recovery_brief_v5(', 'dayu_platform._build_p09_billing_pause_brief_v6(');
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

ALTER FUNCTION dayu_platform._build_p09_billing_pause_brief_v6(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._build_p09_billing_pause_brief_v6(dayu_platform.human_decision_brief_inputs,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
