-- 精确原开仓前驱权限。应用登录只能执行受限 O16 入口。
GRANT SELECT (batch_cutoff_at, created_at, eligible_unit_count, execution_closed_at, execution_failure_code,
    execution_row_version, execution_state, expected_slot_count, expected_unit_count,
    ineligible_expected_proposal_line_count, ineligible_expected_treatment_count,
    ineligible_finalization_receipt_id, ineligible_finalization_receipt_sha256,
    ineligible_finalization_receipt_version, ineligible_finalization_row_version,
    ineligible_finalization_state, ineligible_finalized_at, ineligible_proposal_line_root_sha256,
    ineligible_treatment_root_sha256, ineligible_unit_count, input_row_version, sealed_at,
    slot_manifest_root_sha256, unit_manifest_root_sha256) ON dayu_platform.quant_decision_batches TO dayu_platform_function_owner;
GRANT SELECT (arm_code, arm_id, base_currency, created_at, experiment_config_sha256, experiment_id,
    experiment_version, funding_artifact_content_sha256, funding_artifact_id, funding_artifact_state,
    funding_artifact_version, funding_schema_name, funding_schema_version, head_economic_commit_ordinal,
    head_economic_commit_sha256, head_economic_manifest_root_sha256, opening_artifact_content_sha256,
    opening_artifact_id, opening_artifact_state, opening_artifact_version, opening_manifest_sha256,
    opening_schema_name, opening_schema_version, portfolio_id, portfolio_sha256, portfolio_version,
    row_version, state, tenant_id) ON dayu_platform.shadow_portfolios TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.shadow_portfolios TO dayu_platform_function_owner;
CREATE POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_portfolios
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
GRANT SELECT (arm_code, arm_id, balance_minor, cash_account_id, created_at, created_candidate_id,
    created_decision_batch_id, created_decision_batch_sha256, created_decision_batch_version,
    created_effect_bundle_id, created_effect_bundle_sha256, created_effect_bundle_version,
    created_effect_kind, created_effect_ordinal, created_execution_window_id, created_security_id,
    created_unit_id, created_unit_sha256, created_unit_version, creation_origin, currency,
    experiment_config_sha256, experiment_id, experiment_version, last_candidate_id,
    last_decision_batch_id, last_decision_batch_sha256, last_decision_batch_version,
    last_effect_bundle_id, last_effect_bundle_sha256, last_effect_bundle_version, last_effect_kind,
    last_effect_ordinal, last_execution_window_id, last_security_id, last_unit_id, last_unit_sha256,
    last_unit_version, ledger_cursor, portfolio_id, portfolio_sha256, portfolio_version,
    projection_sha256, reserved_minor, row_version, tenant_id) ON dayu_platform.shadow_cash_accounts TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.shadow_cash_accounts TO dayu_platform_function_owner;
CREATE POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_cash_accounts
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
GRANT UPDATE (row_version) ON dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
CREATE POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_position_lots
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);

-- 私有历史验证器由两个受限入口共用。读取与写入使用各自的物理根事务。
CREATE FUNCTION dayu_shadow_o16._require_cohort_scope_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_read_only boolean
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
BEGIN
    IF current_setting('transaction_isolation') IS DISTINCT FROM 'repeatable read'
       OR current_setting('transaction_read_only') IS DISTINCT FROM (CASE WHEN p_read_only THEN 'on' ELSE 'off' END) THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SHADOW_O16_RUNTIME_TRANSACTION_INVALID';
    END IF;
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR p_experiment IS NULL OR p_experiment='00000000-0000-0000-0000-000000000000'::uuid
       OR p_batch IS NULL OR p_batch='00000000-0000-0000-0000-000000000000'::uuid
       OR p_experiment_version IS NULL OR p_experiment_version<1
       OR p_batch_version IS NULL OR p_batch_version<1
       OR p_experiment_sha IS NULL OR octet_length(p_experiment_sha)<>64
       OR p_experiment_sha::text COLLATE "C" !~ '^[0-9a-f]{64}$'
       OR p_batch_sha IS NULL OR octet_length(p_batch_sha)<>64
       OR p_batch_sha::text COLLATE "C" !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_o16._authorize_v1(p_tenant,'O16_RUN');
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._require_cohort_scope_v1(uuid,uuid,bigint,character,uuid,bigint,character,boolean)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._require_cohort_scope_v1(uuid,uuid,bigint,character,uuid,bigint,character,boolean)
FROM PUBLIC,dayu_o16_cohort_executor,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_o16.read_cohort_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character
) RETURNS TABLE (disposition text,receipt json) LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
BEGIN
    PERFORM dayu_shadow_o16._require_cohort_scope_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,true);
    SELECT history.disposition,history.receipt INTO STRICT disposition,receipt
    FROM dayu_shadow_o16._read_cohort_history_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha) history;
    IF disposition='ABSENT' THEN
        PERFORM dayu_shadow_o16._require_active_tenant_v1(p_tenant);
    END IF;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_o16.materialize_cohort_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character
) RETURNS TABLE (disposition text,receipt json) LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    written bigint;
    collision_state text;
    collision_schema text;
    collision_table text;
    collision_constraint text;
BEGIN
    PERFORM dayu_shadow_o16._require_cohort_scope_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,false);
    SELECT history.disposition,history.receipt INTO STRICT disposition,receipt
    FROM dayu_shadow_o16._read_cohort_history_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha) history;
    IF disposition<>'ABSENT' THEN
        RETURN NEXT;
        RETURN;
    END IF;

    PERFORM dayu_shadow_o16._require_active_tenant_v1(p_tenant);
    BEGIN
        SELECT count(*) INTO written FROM dayu_platform._materialize_staged_o16_cohort_baselines_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    EXCEPTION WHEN serialization_failure OR unique_violation THEN
        GET STACKED DIAGNOSTICS collision_state=RETURNED_SQLSTATE,collision_schema=SCHEMA_NAME,
            collision_table=TABLE_NAME,collision_constraint=CONSTRAINT_NAME;
        RAISE EXCEPTION USING ERRCODE=collision_state,MESSAGE='SHADOW_O16_SCOPED_PUBLICATION_COLLISION',
            SCHEMA=collision_schema,TABLE=collision_table,CONSTRAINT=collision_constraint;
    END;
    SELECT history.disposition,history.receipt INTO STRICT disposition,receipt
    FROM dayu_shadow_o16._read_cohort_history_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha) history;
    IF written<>3 OR disposition IS DISTINCT FROM 'FOUND' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_HISTORY_CONFLICT';
    END IF;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16.materialize_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16.materialize_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_r21_approval_executor,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_shadow_o16.read_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character),
    dayu_shadow_o16.materialize_cohort_v1(uuid,uuid,bigint,character,uuid,bigint,character)
TO dayu_o16_cohort_executor;
