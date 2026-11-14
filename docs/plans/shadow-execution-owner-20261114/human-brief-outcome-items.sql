-- Private read-only projection of six native Q72 source branches.
-- The Q53 publisher owns the final counts and manifest roots. O42 still owns
-- the complete item census, brief identity, item ordinals/hashes and sealing.
CREATE FUNCTION dayu_platform._read_outcome_brief_typed_items_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha char(64)
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    member record;
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    boundary jsonb;
    counts bigint[]:=ARRAY[0::bigint,0,0,0,0,0];
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    invalid constant text:='OUTCOME_BRIEF_SOURCE_UNIVERSE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND s.snapshot_state='SEALED' AND s.row_version=2 AND s.cost_set_state='SEALED'
      AND isfinite(s.sealed_at) AND isfinite(s.cut_sealed_at) AND s.sealed_at>=s.cut_sealed_at;
    IF num_nonnulls(common.portfolio_snapshot_manifest_root_sha256,common.portfolio_outcome_manifest_root_sha256,
           common.unit_outcome_manifest_root_sha256,common.pair_comparison_manifest_root_sha256,
           common.calibration_metric_manifest_root_sha256,common.label_manifest_root_sha256,
           common.forward_snapshot_manifest_root_sha256)<>7
       OR common.expected_portfolio_snapshot_count IS DISTINCT FROM 3
       OR common.expected_portfolio_outcome_count IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    boundary:=to_jsonb(common)-'created_at';
    FOR member IN
        WITH po AS (
            SELECT o.* FROM dayu_platform.portfolio_outcomes o
            JOIN dayu_platform.shadow_portfolio_snapshots v USING
                (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
                 horizon_id,cost_cutoff_at,cost_set_id,cost_set_version,cost_set_sha256,evaluation_version,
                 arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,portfolio_snapshot_sha256)
            JOIN dayu_platform.common_outcome_ledger_cuts c USING
                (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
                 horizon_id,cost_cutoff_at,cost_set_id,cost_set_version,cost_set_sha256,evaluation_version,
                 arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
                 ledger_cut_sha256,economic_commit_ordinal,economic_manifest_root_sha256,economic_commit_sha256)
            WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
                =(p_tenant,p_snapshot,p_snapshot_version)
              AND o.created_at BETWEEN v.created_at AND common.sealed_at
              AND v.created_at>=common.cut_sealed_at
        ), uo AS (
            SELECT o.* FROM dayu_platform.unit_outcomes o
            WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
                =(p_tenant,p_snapshot,p_snapshot_version)
              AND o.created_at BETWEEN common.cut_sealed_at AND common.sealed_at
        ), pd AS (
            SELECT d.* FROM dayu_platform.pair_deltas d
            WHERE (d.tenant_id,d.outcome_snapshot_id,d.outcome_snapshot_version)
                =(p_tenant,p_snapshot,p_snapshot_version)
              AND d.created_at BETWEEN common.cut_sealed_at AND common.sealed_at
        ), ca AS (
            SELECT c.* FROM dayu_platform.assessment_calibration_metrics c
            WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.evaluation_policy_sha256,
                   c.threshold_policy_version,c.threshold_policy_sha256)
                =(p_tenant,p_snapshot,p_snapshot_version,common.evaluation_policy_sha256,
                  common.threshold_policy_version,common.threshold_policy_sha256)
              AND c.created_at BETWEEN common.cut_sealed_at AND common.sealed_at
        ), members(family,rank,kind,source_identity,source_root,suffix) AS (
            SELECT 1,array_position(arms,o.arm_code::text)::bigint,'PORTFOLIO_OUTCOME',o.outcome_sha256,
                common.portfolio_outcome_manifest_root_sha256,jsonb_build_object(
                'po_arm_id',o.arm_id,'po_arm_code',o.arm_code,'po_portfolio_id',o.portfolio_id,
                'po_portfolio_version',o.portfolio_version,'po_portfolio_sha256',o.portfolio_sha256,
                'po_outcome_sha256',o.outcome_sha256) FROM po o
            UNION ALL
            SELECT 2,row_number() OVER (ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text)),
                'UNIT_OUTCOME',o.outcome_sha256,common.unit_outcome_manifest_root_sha256,jsonb_build_object(
                'uo_decision_batch_id',o.decision_batch_id,'uo_decision_batch_version',o.decision_batch_version,
                'uo_decision_batch_sha256',o.decision_batch_sha256,'uo_unit_id',o.unit_id,'uo_unit_version',o.unit_version,
                'uo_unit_sha256',o.unit_sha256,'uo_candidate_id',o.candidate_id,'uo_security_id',o.security_id,
                'uo_arm_id',o.arm_id,'uo_arm_code',o.arm_code,'uo_outcome_sha256',o.outcome_sha256) FROM uo o
            UNION ALL
            SELECT 3,row_number() OVER (ORDER BY d.decision_batch_id,d.unit_id,d.unit_version,
                array_position(arms,d.left_arm_code::text),array_position(arms,d.right_arm_code::text)),
                'PAIR_COMPARISON',d.comparison_sha256,common.pair_comparison_manifest_root_sha256,jsonb_build_object(
                'pd_decision_batch_id',d.decision_batch_id,'pd_decision_batch_version',d.decision_batch_version,
                'pd_decision_batch_sha256',d.decision_batch_sha256,'pd_unit_id',d.unit_id,'pd_unit_version',d.unit_version,
                'pd_unit_sha256',d.unit_sha256,'pd_candidate_id',d.candidate_id,'pd_security_id',d.security_id,
                'pd_left_arm_id',d.left_arm_id,'pd_left_arm_code',d.left_arm_code,'pd_right_arm_id',d.right_arm_id,
                'pd_right_arm_code',d.right_arm_code,'pd_metric_code',d.metric_code,'pd_comparison_state',d.comparison_state,
                'pd_missing_reason',d.missing_reason,'pd_comparison_sha256',d.comparison_sha256) FROM pd d
            UNION ALL
            SELECT 4,row_number() OVER (ORDER BY c.metric_code COLLATE "C",c.decision_bucket COLLATE "C",
                c.confidence_lower_ppm,c.confidence_upper_ppm,c.bucket_key_sha256 COLLATE "C"),
                'CALIBRATION',c.metric_sha256,common.calibration_metric_manifest_root_sha256,jsonb_build_object(
                'cal_threshold_policy_version',c.threshold_policy_version,'cal_threshold_policy_sha256',c.threshold_policy_sha256,
                'cal_metric_code',c.metric_code,'cal_decision_bucket',c.decision_bucket,
                'cal_bucket_key_sha256',c.bucket_key_sha256,'cal_metric_sha256',c.metric_sha256) FROM ca c
            UNION ALL
            SELECT 5,1,'COST_SET',c.cost_set_sha256,c.entry_manifest_root_sha256,'{}'::jsonb
            FROM dayu_platform.model_cost_sets c
            WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.horizon_id,
                   c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
                =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,common.horizon_id,
                  common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version)
              AND c.state='SEALED' AND c.sealed_at<=common.sealed_at
            UNION ALL
            SELECT 6,1,'POLICY_SNAPSHOT',p.policy_snapshot_sha256,common.evaluation_policy_sha256,
                jsonb_build_object('ps_policy_snapshot_id',p.policy_snapshot_id,'ps_policy_snapshot_version',p.policy_snapshot_version,
                    'ps_policy_snapshot_sha256',p.policy_snapshot_sha256)
            FROM dayu_platform.quant_policy_snapshots p
            WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,
                   p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,p.return_window_seconds,
                   p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,p.brief_policy_sha256,p.billing_limitation_mode)
                =(p_tenant,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,
                  common.threshold_policy_version,common.threshold_policy_sha256,common.return_method_version,common.return_window_seconds,
                  common.return_anchor_kind,common.return_anchor_timezone,common.brief_policy_version,common.brief_policy_sha256,
                  common.billing_limitation_mode)
              AND p.state='SEALED' AND p.sealed_at<=common.cut_sealed_at
        )
        SELECT m.* FROM members m ORDER BY m.family,m.rank
    LOOP
        IF member.rank IS NULL OR member.source_identity IS NULL OR member.source_root IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        counts[member.family]:=counts[member.family]+1;
        item:=jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,
            boundary||member.suffix||jsonb_build_object('source_kind',member.kind,'source_sha256',
                dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_OUTCOME_BRIEF_SOURCE_V1',jsonb_build_array(
                    p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha,
                    common.horizon_id,dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
                    common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version,
                    common.evaluation_policy_sha256,member.kind,member.source_identity,member.source_root,member.suffix))));
        RETURN NEXT item;
    END LOOP;
    IF counts IS DISTINCT FROM ARRAY[common.expected_portfolio_outcome_count::bigint,
        common.expected_unit_outcome_count,common.expected_pair_comparison_count,common.expected_calibration_metric_count,1,1] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_outcome_brief_typed_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_outcome_brief_typed_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.shadow_portfolio_snapshots,dayu_platform.portfolio_outcomes,
    dayu_platform.unit_outcomes,dayu_platform.pair_deltas,dayu_platform.assessment_calibration_metrics,
    dayu_platform.model_cost_sets TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,state,sealed_at,
    threshold_policy_version,threshold_policy_sha256,return_method_version,return_window_seconds,return_anchor_kind,
    return_anchor_timezone,brief_policy_version,brief_policy_sha256,billing_limitation_mode)
    ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
