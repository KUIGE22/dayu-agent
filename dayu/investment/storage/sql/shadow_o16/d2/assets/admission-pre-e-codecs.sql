
CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.quant_policy_snapshots) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"policy_snapshot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).policy_snapshot_id::pg_catalog.text) || '}',
    '{"name":"policy_snapshot_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).policy_snapshot_version) || '}',
    '{"name":"policy_snapshot_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).policy_snapshot_sha256) || '}',
    '{"name":"policy_bytes","sql_type":"bytea","value":' || dayu_platform.knowledge_bytea_json_v1((p_row).policy_bytes) || '}',
    '{"name":"lot_rounding","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1((p_row).lot_rounding::pg_catalog.text) || '}',
    '{"name":"caution_cap_ppm","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).caution_cap_ppm) || '}',
    '{"name":"currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).currency) || '}',
    '{"name":"fee_tax_slippage_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).fee_tax_slippage_sha256) || '}',
    '{"name":"risk_t1_fallback_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).risk_t1_fallback_sha256) || '}',
    '{"name":"threshold_policy_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).threshold_policy_version) || '}',
    '{"name":"threshold_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).threshold_policy_sha256) || '}',
    '{"name":"return_method_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).return_method_version) || '}',
    '{"name":"return_window_seconds","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).return_window_seconds) || '}',
    '{"name":"return_anchor_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).return_anchor_kind::pg_catalog.text) || '}',
    '{"name":"return_anchor_timezone","sql_type":"varchar(64)","value":' || dayu_platform.knowledge_text_json_v1((p_row).return_anchor_timezone::pg_catalog.text) || '}',
    '{"name":"brief_policy_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).brief_policy_version) || '}',
    '{"name":"brief_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).brief_policy_sha256) || '}',
    '{"name":"billing_limitation_mode","sql_type":"varchar(40)","value":' || dayu_platform.knowledge_text_json_v1((p_row).billing_limitation_mode::pg_catalog.text) || '}',
    '{"name":"state","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).state::pg_catalog.text) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}',
    '{"name":"sealed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).sealed_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.shadow_portfolios) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"base_currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).base_currency) || '}',
    '{"name":"funding_artifact_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).funding_artifact_id::pg_catalog.text) || '}',
    '{"name":"funding_artifact_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).funding_artifact_version) || '}',
    '{"name":"funding_artifact_content_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).funding_artifact_content_sha256) || '}',
    '{"name":"funding_schema_name","sql_type":"varchar(96)","value":' || dayu_platform.knowledge_text_json_v1((p_row).funding_schema_name::pg_catalog.text) || '}',
    '{"name":"funding_schema_version","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).funding_schema_version) || '}',
    '{"name":"funding_artifact_state","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).funding_artifact_state::pg_catalog.text) || '}',
    '{"name":"opening_manifest_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).opening_manifest_sha256) || '}',
    '{"name":"opening_artifact_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).opening_artifact_id::pg_catalog.text) || '}',
    '{"name":"opening_artifact_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).opening_artifact_version) || '}',
    '{"name":"opening_artifact_content_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).opening_artifact_content_sha256) || '}',
    '{"name":"opening_schema_name","sql_type":"varchar(96)","value":' || dayu_platform.knowledge_text_json_v1((p_row).opening_schema_name::pg_catalog.text) || '}',
    '{"name":"opening_schema_version","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).opening_schema_version) || '}',
    '{"name":"opening_artifact_state","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).opening_artifact_state::pg_catalog.text) || '}',
    '{"name":"head_economic_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).head_economic_commit_ordinal) || '}',
    '{"name":"head_economic_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).head_economic_manifest_root_sha256) || '}',
    '{"name":"head_economic_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).head_economic_commit_sha256) || '}',
    '{"name":"state","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).state::pg_catalog.text) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.baseline_allocation_lines) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"baseline_allocation_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).baseline_allocation_batch_id::pg_catalog.text) || '}',
    '{"name":"baseline_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).baseline_version) || '}',
    '{"name":"baseline_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_sha256) || '}',
    '{"name":"unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).unit_id::pg_catalog.text) || '}',
    '{"name":"unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).unit_version) || '}',
    '{"name":"unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_sha256) || '}',
    '{"name":"candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).candidate_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).line_ordinal) || '}',
    '{"name":"current_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).current_quantity) || '}',
    '{"name":"baseline_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).baseline_target_quantity) || '}',
    '{"name":"delta_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).delta_quantity) || '}',
    '{"name":"side","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).side::pg_catalog.text) || '}',
    '{"name":"risk_direction","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1((p_row).risk_direction::pg_catalog.text) || '}',
    '{"name":"lot_size","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).lot_size) || '}',
    '{"name":"reference_price_minor","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).reference_price_minor) || '}',
    '{"name":"required_cash_minor","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).required_cash_minor) || '}',
    '{"name":"no_trade_reason","sql_type":"varchar(48)","value":' || dayu_platform.knowledge_text_json_v1((p_row).no_trade_reason::pg_catalog.text) || '}',
    '{"name":"line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).line_sha256) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}',
    '{"name":"eligibility_disposition","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).eligibility_disposition::pg_catalog.text) || '}',
    '{"name":"ineligible_reason","sql_type":"varchar(48)","value":' || dayu_platform.knowledge_text_json_v1((p_row).ineligible_reason::pg_catalog.text) || '}',
    '{"name":"eligibility_policy_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).eligibility_policy_version) || '}',
    '{"name":"eligibility_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_policy_sha256) || '}',
    '{"name":"eligibility_input_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_input_sha256) || '}',
    '{"name":"eligibility_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).eligibility_receipt_id::pg_catalog.text) || '}',
    '{"name":"eligibility_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).eligibility_receipt_version) || '}',
    '{"name":"eligibility_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_receipt_sha256) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.trade_proposals) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"baseline_allocation_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).baseline_allocation_batch_id::pg_catalog.text) || '}',
    '{"name":"baseline_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).baseline_version) || '}',
    '{"name":"baseline_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_sha256) || '}',
    '{"name":"proposal_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).proposal_id::pg_catalog.text) || '}',
    '{"name":"proposal_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).proposal_version) || '}',
    '{"name":"proposal_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_sha256) || '}',
    '{"name":"input_fingerprint","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).input_fingerprint) || '}',
    '{"name":"unit_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_manifest_root_sha256) || '}',
    '{"name":"security_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).security_manifest_root_sha256) || '}',
    '{"name":"proposal_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_policy_sha256) || '}',
    '{"name":"baseline_treatment_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_treatment_root_sha256) || '}',
    '{"name":"proposal_line_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_line_root_sha256) || '}',
    '{"name":"reducer_version","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).reducer_version) || '}',
    '{"name":"expected_line_count","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).expected_line_count) || '}',
    '{"name":"fallback_count","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).fallback_count) || '}',
    '{"name":"cancelled_count","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).cancelled_count) || '}',
    '{"name":"failed_closed_count","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).failed_closed_count) || '}',
    '{"name":"ineligible_count","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).ineligible_count) || '}',
    '{"name":"state","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1((p_row).state::pg_catalog.text) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}',
    '{"name":"sealed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).sealed_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.trade_proposal_lines) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"proposal_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).proposal_id::pg_catalog.text) || '}',
    '{"name":"proposal_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).proposal_version) || '}',
    '{"name":"proposal_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_sha256) || '}',
    '{"name":"unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).unit_id::pg_catalog.text) || '}',
    '{"name":"unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).unit_version) || '}',
    '{"name":"unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_sha256) || '}',
    '{"name":"candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).candidate_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"baseline_allocation_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).baseline_allocation_batch_id::pg_catalog.text) || '}',
    '{"name":"baseline_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).baseline_version) || '}',
    '{"name":"baseline_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_sha256) || '}',
    '{"name":"baseline_line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).baseline_line_ordinal) || '}',
    '{"name":"baseline_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_line_sha256) || '}',
    '{"name":"treatment_line_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).treatment_line_id::pg_catalog.text) || '}',
    '{"name":"treatment_line_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).treatment_line_version) || '}',
    '{"name":"treatment_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).treatment_line_sha256) || '}',
    '{"name":"line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).line_ordinal) || '}',
    '{"name":"current_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).current_quantity) || '}',
    '{"name":"baseline_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).baseline_target_quantity) || '}',
    '{"name":"proposed_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).proposed_target_quantity) || '}',
    '{"name":"line_disposition","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1((p_row).line_disposition::pg_catalog.text) || '}',
    '{"name":"treatment_reason","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).treatment_reason::pg_catalog.text) || '}',
    '{"name":"fallback_marker","sql_type":"varchar(48)","value":' || dayu_platform.knowledge_text_json_v1((p_row).fallback_marker::pg_catalog.text) || '}',
    '{"name":"closed_reason","sql_type":"varchar(64)","value":' || dayu_platform.knowledge_text_json_v1((p_row).closed_reason::pg_catalog.text) || '}',
    '{"name":"line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).line_sha256) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.risk_verdicts) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"proposal_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).proposal_id::pg_catalog.text) || '}',
    '{"name":"proposal_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).proposal_version) || '}',
    '{"name":"proposal_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_sha256) || '}',
    '{"name":"unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).unit_id::pg_catalog.text) || '}',
    '{"name":"unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).unit_version) || '}',
    '{"name":"unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_sha256) || '}',
    '{"name":"candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).candidate_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"baseline_allocation_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).baseline_allocation_batch_id::pg_catalog.text) || '}',
    '{"name":"baseline_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).baseline_version) || '}',
    '{"name":"baseline_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_sha256) || '}',
    '{"name":"baseline_line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).baseline_line_ordinal) || '}',
    '{"name":"baseline_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_line_sha256) || '}',
    '{"name":"treatment_line_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).treatment_line_id::pg_catalog.text) || '}',
    '{"name":"treatment_line_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).treatment_line_version) || '}',
    '{"name":"treatment_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).treatment_line_sha256) || '}',
    '{"name":"proposal_line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).proposal_line_ordinal) || '}',
    '{"name":"proposal_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_line_sha256) || '}',
    '{"name":"risk_verdict_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).risk_verdict_id::pg_catalog.text) || '}',
    '{"name":"verdict","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).verdict::pg_catalog.text) || '}',
    '{"name":"current_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).current_quantity) || '}',
    '{"name":"accepted_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).accepted_target_quantity) || '}',
    '{"name":"accepted_delta_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).accepted_delta_quantity) || '}',
    '{"name":"lot_size","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).lot_size) || '}',
    '{"name":"reason_code","sql_type":"varchar(48)","value":' || dayu_platform.knowledge_text_json_v1((p_row).reason_code::pg_catalog.text) || '}',
    '{"name":"portfolio_snapshot_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_snapshot_sha256) || '}',
    '{"name":"market_snapshot_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).market_snapshot_sha256) || '}',
    '{"name":"risk_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).risk_policy_sha256) || '}',
    '{"name":"verdict_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).verdict_sha256) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.treatment_lines) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).unit_id::pg_catalog.text) || '}',
    '{"name":"unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).unit_version) || '}',
    '{"name":"unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_sha256) || '}',
    '{"name":"candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).candidate_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"baseline_allocation_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).baseline_allocation_batch_id::pg_catalog.text) || '}',
    '{"name":"baseline_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).baseline_version) || '}',
    '{"name":"baseline_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_sha256) || '}',
    '{"name":"baseline_line_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).baseline_line_ordinal) || '}',
    '{"name":"baseline_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).baseline_line_sha256) || '}',
    '{"name":"eligibility_disposition","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).eligibility_disposition::pg_catalog.text) || '}',
    '{"name":"ineligible_reason","sql_type":"varchar(48)","value":' || dayu_platform.knowledge_text_json_v1((p_row).ineligible_reason::pg_catalog.text) || '}',
    '{"name":"eligibility_policy_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).eligibility_policy_version) || '}',
    '{"name":"eligibility_policy_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_policy_sha256) || '}',
    '{"name":"eligibility_input_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_input_sha256) || '}',
    '{"name":"eligibility_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).eligibility_receipt_id::pg_catalog.text) || '}',
    '{"name":"eligibility_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).eligibility_receipt_version) || '}',
    '{"name":"eligibility_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).eligibility_receipt_sha256) || '}',
    '{"name":"treatment_line_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).treatment_line_id::pg_catalog.text) || '}',
    '{"name":"treatment_line_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).treatment_line_version) || '}',
    '{"name":"primary_invocation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).primary_invocation_id::pg_catalog.text) || '}',
    '{"name":"primary_invocation_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).primary_invocation_version) || '}',
    '{"name":"primary_intent_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).primary_intent_sha256) || '}',
    '{"name":"assessment_execution_evidence_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).assessment_execution_evidence_id::pg_catalog.text) || '}',
    '{"name":"evidence_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).evidence_version) || '}',
    '{"name":"evidence_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).evidence_sha256) || '}',
    '{"name":"evidence_state","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).evidence_state::pg_catalog.text) || '}',
    '{"name":"consumption_disposition","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1((p_row).consumption_disposition::pg_catalog.text) || '}',
    '{"name":"assessment_present","sql_type":"boolean","value":' || COALESCE(pg_catalog.to_json((p_row).assessment_present)::pg_catalog.text,'null') || '}',
    '{"name":"assessment_state","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).assessment_state::pg_catalog.text) || '}',
    '{"name":"assessment_ref_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).assessment_ref_sha256) || '}',
    '{"name":"a1_binding_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).a1_binding_id::pg_catalog.text) || '}',
    '{"name":"a1_binding_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).a1_binding_sha256) || '}',
    '{"name":"a2_binding_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).a2_binding_id::pg_catalog.text) || '}',
    '{"name":"a2_binding_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).a2_binding_sha256) || '}',
    '{"name":"current_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).current_quantity) || '}',
    '{"name":"baseline_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).baseline_target_quantity) || '}',
    '{"name":"treated_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).treated_target_quantity) || '}',
    '{"name":"treatment_reason","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).treatment_reason::pg_catalog.text) || '}',
    '{"name":"fallback_marker","sql_type":"varchar(64)","value":' || dayu_platform.knowledge_text_json_v1((p_row).fallback_marker::pg_catalog.text) || '}',
    '{"name":"closed_reason","sql_type":"varchar(64)","value":' || dayu_platform.knowledge_text_json_v1((p_row).closed_reason::pg_catalog.text) || '}',
    '{"name":"treatment_line_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).treatment_line_sha256) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.shadow_cash_accounts) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"cash_account_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).cash_account_id::pg_catalog.text) || '}',
    '{"name":"currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).currency) || '}',
    '{"name":"creation_origin","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).creation_origin::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_decision_batch_version) || '}',
    '{"name":"created_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_decision_batch_sha256) || '}',
    '{"name":"created_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_unit_id::pg_catalog.text) || '}',
    '{"name":"created_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_unit_version) || '}',
    '{"name":"created_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_unit_sha256) || '}',
    '{"name":"created_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_candidate_id::pg_catalog.text) || '}',
    '{"name":"created_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_security_id::pg_catalog.text) || '}',
    '{"name":"created_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_execution_window_id::pg_catalog.text) || '}',
    '{"name":"created_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_kind::pg_catalog.text) || '}',
    '{"name":"created_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).created_effect_ordinal) || '}',
    '{"name":"created_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"created_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_effect_bundle_version) || '}',
    '{"name":"created_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_effect_bundle_sha256) || '}',
    '{"name":"last_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"last_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_decision_batch_version) || '}',
    '{"name":"last_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_decision_batch_sha256) || '}',
    '{"name":"last_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_unit_id::pg_catalog.text) || '}',
    '{"name":"last_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_unit_version) || '}',
    '{"name":"last_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_unit_sha256) || '}',
    '{"name":"last_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_candidate_id::pg_catalog.text) || '}',
    '{"name":"last_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_security_id::pg_catalog.text) || '}',
    '{"name":"last_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_execution_window_id::pg_catalog.text) || '}',
    '{"name":"last_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_kind::pg_catalog.text) || '}',
    '{"name":"last_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).last_effect_ordinal) || '}',
    '{"name":"last_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"last_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_effect_bundle_version) || '}',
    '{"name":"last_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_effect_bundle_sha256) || '}',
    '{"name":"balance_minor","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).balance_minor) || '}',
    '{"name":"reserved_minor","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).reserved_minor) || '}',
    '{"name":"ledger_cursor","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).ledger_cursor) || '}',
    '{"name":"projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).projection_sha256) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.shadow_position_lots) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).lot_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"acquired_market_date","sql_type":"date","value":' || dayu_platform.c9_native_date_json_v1((p_row).acquired_market_date) || '}',
    '{"name":"creation_origin","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).creation_origin::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_decision_batch_version) || '}',
    '{"name":"created_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_decision_batch_sha256) || '}',
    '{"name":"created_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_unit_id::pg_catalog.text) || '}',
    '{"name":"created_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_unit_version) || '}',
    '{"name":"created_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_unit_sha256) || '}',
    '{"name":"created_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_candidate_id::pg_catalog.text) || '}',
    '{"name":"created_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_security_id::pg_catalog.text) || '}',
    '{"name":"created_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_execution_window_id::pg_catalog.text) || '}',
    '{"name":"created_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_kind::pg_catalog.text) || '}',
    '{"name":"created_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).created_effect_ordinal) || '}',
    '{"name":"created_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"created_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_effect_bundle_version) || '}',
    '{"name":"created_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_effect_bundle_sha256) || '}',
    '{"name":"last_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"last_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_decision_batch_version) || '}',
    '{"name":"last_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_decision_batch_sha256) || '}',
    '{"name":"last_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_unit_id::pg_catalog.text) || '}',
    '{"name":"last_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_unit_version) || '}',
    '{"name":"last_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_unit_sha256) || '}',
    '{"name":"last_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_candidate_id::pg_catalog.text) || '}',
    '{"name":"last_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_security_id::pg_catalog.text) || '}',
    '{"name":"last_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_execution_window_id::pg_catalog.text) || '}',
    '{"name":"last_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_kind::pg_catalog.text) || '}',
    '{"name":"last_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).last_effect_ordinal) || '}',
    '{"name":"last_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"last_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_effect_bundle_version) || '}',
    '{"name":"last_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_effect_bundle_sha256) || '}',
    '{"name":"creating_order_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).creating_order_id::pg_catalog.text) || '}',
    '{"name":"creating_order_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).creating_order_version) || '}',
    '{"name":"creating_order_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).creating_order_sha256) || '}',
    '{"name":"creating_fill_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).creating_fill_id::pg_catalog.text) || '}',
    '{"name":"creating_fill_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).creating_fill_ordinal) || '}',
    '{"name":"creating_fill_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).creating_fill_sha256) || '}',
    '{"name":"quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).quantity) || '}',
    '{"name":"settled_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).settled_quantity) || '}',
    '{"name":"reserved_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).reserved_quantity) || '}',
    '{"name":"unit_cost_minor","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).unit_cost_minor) || '}',
    '{"name":"currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).currency) || '}',
    '{"name":"lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).lot_creation_sha256) || '}',
    '{"name":"projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).projection_sha256) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.shadow_reservations) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).decision_batch_id::pg_catalog.text) || '}',
    '{"name":"decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).decision_batch_version) || '}',
    '{"name":"decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).decision_batch_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).unit_id::pg_catalog.text) || '}',
    '{"name":"unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).unit_version) || '}',
    '{"name":"unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).unit_sha256) || '}',
    '{"name":"candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).candidate_id::pg_catalog.text) || '}',
    '{"name":"security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).security_id::pg_catalog.text) || '}',
    '{"name":"execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).execution_window_id::pg_catalog.text) || '}',
    '{"name":"reservation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_id::pg_catalog.text) || '}',
    '{"name":"effect_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).effect_key_sha256) || '}',
    '{"name":"resource_kind","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).resource_kind::pg_catalog.text) || '}',
    '{"name":"reservation_purpose","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_purpose::pg_catalog.text) || '}',
    '{"name":"cash_account_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).cash_account_id::pg_catalog.text) || '}',
    '{"name":"cash_currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).cash_currency) || '}',
    '{"name":"position_lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).position_lot_id::pg_catalog.text) || '}',
    '{"name":"position_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).position_security_id::pg_catalog.text) || '}',
    '{"name":"position_lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).position_lot_creation_sha256) || '}',
    '{"name":"resource_identity_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).resource_identity_sha256) || '}',
    '{"name":"initial_amount","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).initial_amount) || '}',
    '{"name":"filled_amount","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).filled_amount) || '}',
    '{"name":"released_amount","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).released_amount) || '}',
    '{"name":"remaining_amount","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).remaining_amount) || '}',
    '{"name":"state","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1((p_row).state::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"created_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_decision_batch_version) || '}',
    '{"name":"created_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_decision_batch_sha256) || '}',
    '{"name":"created_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_unit_id::pg_catalog.text) || '}',
    '{"name":"created_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_unit_version) || '}',
    '{"name":"created_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_unit_sha256) || '}',
    '{"name":"created_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_candidate_id::pg_catalog.text) || '}',
    '{"name":"created_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_security_id::pg_catalog.text) || '}',
    '{"name":"created_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_execution_window_id::pg_catalog.text) || '}',
    '{"name":"created_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_kind::pg_catalog.text) || '}',
    '{"name":"created_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).created_effect_ordinal) || '}',
    '{"name":"created_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).created_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"created_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).created_effect_bundle_version) || '}',
    '{"name":"created_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).created_effect_bundle_sha256) || '}',
    '{"name":"last_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"last_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_decision_batch_version) || '}',
    '{"name":"last_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_decision_batch_sha256) || '}',
    '{"name":"last_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_unit_id::pg_catalog.text) || '}',
    '{"name":"last_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_unit_version) || '}',
    '{"name":"last_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_unit_sha256) || '}',
    '{"name":"last_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_candidate_id::pg_catalog.text) || '}',
    '{"name":"last_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_security_id::pg_catalog.text) || '}',
    '{"name":"last_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_execution_window_id::pg_catalog.text) || '}',
    '{"name":"last_effect_kind","sql_type":"varchar(24)","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_kind::pg_catalog.text) || '}',
    '{"name":"last_effect_ordinal","sql_type":"integer","value":' || dayu_platform.knowledge_int4_json_v1((p_row).last_effect_ordinal) || '}',
    '{"name":"last_effect_bundle_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).last_effect_bundle_id::pg_catalog.text) || '}',
    '{"name":"last_effect_bundle_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).last_effect_bundle_version) || '}',
    '{"name":"last_effect_bundle_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).last_effect_bundle_sha256) || '}',
    '{"name":"reservation_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_creation_sha256) || '}',
    '{"name":"projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).projection_sha256) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}',
    '{"name":"closed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).closed_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(p_row dayu_platform.shadow_projection_receipts) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).experiment_id::pg_catalog.text) || '}',
    '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).experiment_version) || '}',
    '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).experiment_config_sha256) || '}',
    '{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_id::pg_catalog.text) || '}',
    '{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1((p_row).arm_code::pg_catalog.text) || '}',
    '{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).portfolio_id::pg_catalog.text) || '}',
    '{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).portfolio_version) || '}',
    '{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).portfolio_sha256) || '}',
    '{"name":"projection_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).projection_receipt_id::pg_catalog.text) || '}',
    '{"name":"projection_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).projection_receipt_version) || '}',
    '{"name":"subject_kind","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1((p_row).subject_kind::pg_catalog.text) || '}',
    '{"name":"economic_operation_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).economic_operation_key_sha256) || '}',
    '{"name":"economic_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).economic_commit_ordinal) || '}',
    '{"name":"economic_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).economic_manifest_root_sha256) || '}',
    '{"name":"economic_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).economic_commit_sha256) || '}',
    '{"name":"authority_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).authority_commit_ordinal) || '}',
    '{"name":"authority_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).authority_manifest_root_sha256) || '}',
    '{"name":"authority_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).authority_commit_sha256) || '}',
    '{"name":"prior_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).prior_commit_ordinal) || '}',
    '{"name":"prior_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).prior_manifest_root_sha256) || '}',
    '{"name":"prior_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).prior_commit_sha256) || '}',
    '{"name":"economic_operation_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1((p_row).economic_operation_kind::pg_catalog.text) || '}',
    '{"name":"economic_business_manifest_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).economic_business_manifest_sha256) || '}',
    '{"name":"observed_row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).observed_row_version) || '}',
    '{"name":"observed_projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).observed_projection_sha256) || '}',
    '{"name":"lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).lot_id::pg_catalog.text) || '}',
    '{"name":"lot_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).lot_security_id::pg_catalog.text) || '}',
    '{"name":"lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).lot_creation_sha256) || '}',
    '{"name":"reservation_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_decision_batch_id::pg_catalog.text) || '}',
    '{"name":"reservation_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).reservation_decision_batch_version) || '}',
    '{"name":"reservation_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_decision_batch_sha256) || '}',
    '{"name":"reservation_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_unit_id::pg_catalog.text) || '}',
    '{"name":"reservation_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).reservation_unit_version) || '}',
    '{"name":"reservation_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_unit_sha256) || '}',
    '{"name":"reservation_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_candidate_id::pg_catalog.text) || '}',
    '{"name":"reservation_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_security_id::pg_catalog.text) || '}',
    '{"name":"reservation_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_execution_window_id::pg_catalog.text) || '}',
    '{"name":"reservation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_id::pg_catalog.text) || '}',
    '{"name":"reservation_effect_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_effect_key_sha256) || '}',
    '{"name":"reservation_purpose","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_purpose::pg_catalog.text) || '}',
    '{"name":"reservation_resource_kind","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_resource_kind::pg_catalog.text) || '}',
    '{"name":"reservation_cash_account_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_cash_account_id::pg_catalog.text) || '}',
    '{"name":"reservation_cash_currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_cash_currency) || '}',
    '{"name":"reservation_position_lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_position_lot_id::pg_catalog.text) || '}',
    '{"name":"reservation_position_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).reservation_position_security_id::pg_catalog.text) || '}',
    '{"name":"reservation_position_lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_position_lot_creation_sha256) || '}',
    '{"name":"reservation_resource_identity_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_resource_identity_sha256) || '}',
    '{"name":"reservation_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).reservation_creation_sha256) || '}',
    '{"name":"projection_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).projection_receipt_sha256) || '}',
    '{"name":"observed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).observed_at) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts) FROM PUBLIC;
