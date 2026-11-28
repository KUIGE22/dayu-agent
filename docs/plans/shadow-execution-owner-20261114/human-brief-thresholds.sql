-- Read-only O42 evidence for approved literal cost and portfolio rules.
-- Other selectors and the external gate registry must independently close.
CREATE FUNCTION dayu_platform._read_brief_threshold_observations_v1(
    p_common dayu_platform.common_outcome_snapshots
) RETURNS TABLE(rule_ordinal integer,threshold_code text,purpose text,observed_value_bytes bytea,
    threshold_value_bytes bytea,requirement_met boolean,pause_required boolean,source_kind text,source_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    policy record;
    rule jsonb;
    selector jsonb;
    reading dayu_platform.human_decision_brief_input_items%ROWTYPE;
    cost dayu_platform.model_cost_sets%ROWTYPE;
    portfolio dayu_platform.portfolio_outcomes%ROWTYPE;
    observed numeric;
    threshold numeric;
    scalar_kind text;
    expected_kind text;
    invalid constant text:='BRIEF_THRESHOLD_AUTHORITY_INVALID';
BEGIN
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(p_common);
    FOR rule IN SELECT value FROM jsonb_array_elements(policy.brief_policy_body->'threshold_rules') LOOP
        selector:=rule->'selector';
        rule_ordinal:=(rule->>'ordinal')::integer;
        threshold_code:=rule->>'threshold_code';
        purpose:=rule->>'purpose';
        threshold:=(rule->'threshold'->>'value')::numeric;
        scalar_kind:=rule->'threshold'->>'kind';
        CASE selector->>'kind'
        WHEN 'COST_SET_TOTAL_MINOR' THEN
            expected_kind:='I38_MINOR';
            source_kind:='COST_SET';
            SELECT c.* INTO STRICT cost FROM dayu_platform.model_cost_sets c
            WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.horizon_id,
                   c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
                =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                  p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,
                  p_common.cost_set_sha256,p_common.evaluation_version)
              AND c.state='SEALED' AND isfinite(c.sealed_at) AND c.sealed_at<=p_common.cut_sealed_at;
            observed:=cost.total_effective_cost_minor;
            SELECT i.* INTO STRICT reading FROM dayu_platform._read_outcome_brief_typed_items_v1(
                p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256) i
            WHERE i.source_kind='COST_SET';
        WHEN 'PORTFOLIO_METRIC' THEN
            expected_kind:=CASE WHEN selector->>'metric' IN ('FEE_MINOR','MODEL_COST_MINOR') THEN 'I38_MINOR'
                ELSE 'I32_PPM' END;
            source_kind:='PORTFOLIO_OUTCOME';
            SELECT i.* INTO STRICT reading FROM dayu_platform._read_outcome_brief_typed_items_v1(
                p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256) i
            WHERE i.source_kind='PORTFOLIO_OUTCOME' AND i.po_arm_code=selector->>'arm_code';
            SELECT o.* INTO STRICT portfolio FROM dayu_platform.portfolio_outcomes o
            WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
                   o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,
                   o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.outcome_sha256)
                =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                  p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
                  reading.po_arm_id,reading.po_arm_code,reading.po_portfolio_id,reading.po_portfolio_version,
                  reading.po_portfolio_sha256,reading.po_outcome_sha256);
            observed:=CASE selector->>'metric'
                WHEN 'RETURN_PPM' THEN portfolio.return_ppm
                WHEN 'DRAWDOWN_PPM' THEN portfolio.drawdown_ppm
                WHEN 'TURNOVER_PPM' THEN portfolio.turnover_ppm
                WHEN 'EXPOSURE_PPM' THEN portfolio.exposure_ppm
                WHEN 'FEE_MINOR' THEN portfolio.fee_minor
                WHEN 'MODEL_COST_MINOR' THEN portfolio.model_cost_minor END;
        ELSE
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_THRESHOLD_SELECTOR_UNAVAILABLE';
        END CASE;
        IF observed IS NULL OR reading.source_sha256 IS NULL OR scalar_kind IS DISTINCT FROM expected_kind
           OR (scalar_kind='I32_PPM' AND threshold NOT BETWEEN -2147483648 AND 2147483647) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        requirement_met:=CASE rule->>'comparison' WHEN 'AT_LEAST' THEN observed>=threshold ELSE observed<=threshold END;
        pause_required:=purpose='STOP' AND NOT requirement_met;
        source_sha256:=reading.source_sha256;
        -- Full numeric width is retained as a signed decimal lexeme.
        observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(
            json_build_object('kind',scalar_kind,'value',observed::text),1);
        threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(
            json_build_object('kind',scalar_kind,'value',threshold::text,'comparison',rule->>'comparison',
                'brief_policy_sha256',policy.brief_policy_sha256,'rule_ordinal',rule_ordinal,'threshold_code',threshold_code),1);
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_threshold_observations_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_threshold_observations_v1(dayu_platform.common_outcome_snapshots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
