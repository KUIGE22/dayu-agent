
CREATE FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(p_row dayu_shadow_execution.shadow_execution_requests) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).tenant_id::pg_catalog.text) || '}',
    '{"name":"request_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).request_id::pg_catalog.text) || '}',
    '{"name":"job_run_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).job_run_id::pg_catalog.text) || '}',
    '{"name":"definition_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).definition_id::pg_catalog.text) || '}',
    '{"name":"actor_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).actor_id::pg_catalog.text) || '}',
    '{"name":"token_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).token_id::pg_catalog.text) || '}',
    '{"name":"permission_key","sql_type":"text","value":' || dayu_platform.knowledge_text_json_v1((p_row).permission_key) || '}',
    '{"name":"proposal_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).proposal_id::pg_catalog.text) || '}',
    '{"name":"proposal_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).proposal_version) || '}',
    '{"name":"proposal_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).proposal_sha256) || '}',
    '{"name":"source_refs_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).source_refs_sha256) || '}',
    '{"name":"job_payload_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).job_payload_sha256) || '}',
    '{"name":"job_request_fingerprint","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).job_request_fingerprint) || '}',
    '{"name":"idempotency_key","sql_type":"text","value":' || dayu_platform.knowledge_text_json_v1((p_row).idempotency_key) || '}',
    '{"name":"available_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).available_at) || '}',
    '{"name":"deadline_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).deadline_at) || '}',
    '{"name":"auth_checked_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).auth_checked_at) || '}',
    '{"name":"enqueue_user_role_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).enqueue_user_role_id::pg_catalog.text) || '}',
    '{"name":"enqueue_role_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).enqueue_role_id::pg_catalog.text) || '}',
    '{"name":"enqueue_role_permission_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).enqueue_role_permission_id::pg_catalog.text) || '}',
    '{"name":"enqueue_permission_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).enqueue_permission_id::pg_catalog.text) || '}',
    '{"name":"request_record_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).request_record_sha256) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(p_row dayu_platform.shadow_orders) RETURNS pg_catalog.json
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
    '{"name":"admission_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).admission_id::pg_catalog.text) || '}',
    '{"name":"admission_effect_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).admission_effect_key_sha256) || '}',
    '{"name":"admission_reservation_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).admission_reservation_manifest_root_sha256) || '}',
    '{"name":"order_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1((p_row).order_id::pg_catalog.text) || '}',
    '{"name":"order_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).order_version) || '}',
    '{"name":"order_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).order_sha256) || '}',
    '{"name":"current_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).current_quantity) || '}',
    '{"name":"accepted_target_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).accepted_target_quantity) || '}',
    '{"name":"accepted_delta_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).accepted_delta_quantity) || '}',
    '{"name":"side","sql_type":"varchar(4)","value":' || dayu_platform.knowledge_text_json_v1((p_row).side::pg_catalog.text) || '}',
    '{"name":"ordered_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).ordered_quantity) || '}',
    '{"name":"lot_size","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).lot_size) || '}',
    '{"name":"filled_quantity","sql_type":"numeric(38,0)","value":' || dayu_platform.knowledge_numeric_json_v1((p_row).filled_quantity) || '}',
    '{"name":"state","sql_type":"varchar(20)","value":' || dayu_platform.knowledge_text_json_v1((p_row).state::pg_catalog.text) || '}',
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
    '{"name":"projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1((p_row).projection_sha256) || '}',
    '{"name":"row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1((p_row).row_version) || '}',
    '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).created_at) || '}',
    '{"name":"closed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1((p_row).closed_at) || '}'
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders) FROM PUBLIC;
