-- Exact native Q80/Q81 digest functions from the frozen knowledge archive.
CREATE FUNCTION dayu_platform.knowledge_q080_content_json_v1(p_row dayu_platform.human_decision_safety_incident_receipts)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_q080_content_json_v1$BEGIN
    -- 参数：完整row80固定composite；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN '[' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256) || '}' || ',' ||
        '{"name":"incident_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.incident_id::text) || '}' || ',' ||
        '{"name":"incident_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.incident_version) || '}' || ',' ||
        '{"name":"incident_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.incident_kind) || '}' || ',' ||
        '{"name":"incident_state","sql_type":"varchar(12)","value":' || dayu_platform.knowledge_text_json_v1(p_row.incident_state) || '}' || ',' ||
        '{"name":"incident_subject_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.incident_subject_sha256) || '}' || ',' ||
        '{"name":"host_invocation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_invocation_id::text) || '}' || ',' ||
        '{"name":"host_invocation_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.host_invocation_version) || '}' || ',' ||
        '{"name":"host_invocation_intent_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.host_invocation_intent_sha256) || '}' || ',' ||
        '{"name":"host_result_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_result_id::text) || '}' || ',' ||
        '{"name":"host_result_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.host_result_version) || '}' || ',' ||
        '{"name":"host_result_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.host_result_sha256) || '}' || ',' ||
        '{"name":"host_outcome","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_outcome) || '}' || ',' ||
        '{"name":"security_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.security_receipt_id::text) || '}' || ',' ||
        '{"name":"security_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.security_receipt_version) || '}' || ',' ||
        '{"name":"security_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.security_receipt_sha256) || '}' || ',' ||
        '{"name":"ledger_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.ledger_receipt_id::text) || '}' || ',' ||
        '{"name":"ledger_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.ledger_receipt_version) || '}' || ',' ||
        '{"name":"ledger_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.ledger_receipt_sha256) || '}' || ',' ||
        '{"name":"ledger_verification_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.ledger_verification_kind) || '}' || ',' ||
        '{"name":"billing_invocation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_invocation_id::text) || '}' || ',' ||
        '{"name":"billing_invocation_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_invocation_version) || '}' || ',' ||
        '{"name":"billing_invocation_intent_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_invocation_intent_sha256) || '}' || ',' ||
        '{"name":"billing_match_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_match_id::text) || '}' || ',' ||
        '{"name":"billing_match_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_match_version) || '}' || ',' ||
        '{"name":"billing_match_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_match_sha256) || '}' || ',' ||
        '{"name":"billing_match_status","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_match_status) || '}' || ',' ||
        '{"name":"billing_cost_resolution_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_cost_resolution_id::text) || '}' || ',' ||
        '{"name":"billing_cost_resolution_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_cost_resolution_version) || '}' || ',' ||
        '{"name":"billing_cost_resolution_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_cost_resolution_sha256) || '}' || ',' ||
        '{"name":"billing_effective_cost_basis","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_effective_cost_basis) || '}' || ',' ||
        '{"name":"billing_status","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_status) || '}' || ',' ||
        '{"name":"observed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1(p_row.observed_at) || '}' || ',' ||
        '{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1(p_row.created_at) || '}' || ']';
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_q080_content_json_v1$;

ALTER FUNCTION dayu_platform.knowledge_q080_content_json_v1(dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_q080_content_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_q080_content_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_q080_content_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_content_preimage_v1(p_row dayu_platform.human_decision_safety_incident_receipts)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_content_preimage_v1$BEGIN
    -- 参数：完整row80固定composite；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('DAYU_SAFETY_INCIDENT_CONTENT_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to(dayu_platform.knowledge_q080_content_json_v1(p_row), 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_content_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_subject_json_v1(p_row dayu_platform.human_decision_safety_incident_receipts)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_subject_json_v1$BEGIN
    -- 参数：完整row80固定typed subject；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN '[' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256) || '}' || ',' ||
        '{"name":"incident_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.incident_kind) || '}' || ',' ||
        '{"name":"host_invocation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_invocation_id::text) || '}' || ',' ||
        '{"name":"host_invocation_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.host_invocation_version) || '}' || ',' ||
        '{"name":"host_invocation_intent_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.host_invocation_intent_sha256) || '}' || ',' ||
        '{"name":"host_result_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_result_id::text) || '}' || ',' ||
        '{"name":"host_result_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.host_result_version) || '}' || ',' ||
        '{"name":"host_result_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.host_result_sha256) || '}' || ',' ||
        '{"name":"host_outcome","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.host_outcome) || '}' || ',' ||
        '{"name":"security_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.security_receipt_id::text) || '}' || ',' ||
        '{"name":"security_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.security_receipt_version) || '}' || ',' ||
        '{"name":"security_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.security_receipt_sha256) || '}' || ',' ||
        '{"name":"ledger_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.ledger_receipt_id::text) || '}' || ',' ||
        '{"name":"ledger_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.ledger_receipt_version) || '}' || ',' ||
        '{"name":"ledger_receipt_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.ledger_receipt_sha256) || '}' || ',' ||
        '{"name":"ledger_verification_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.ledger_verification_kind) || '}' || ',' ||
        '{"name":"billing_invocation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_invocation_id::text) || '}' || ',' ||
        '{"name":"billing_invocation_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_invocation_version) || '}' || ',' ||
        '{"name":"billing_invocation_intent_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_invocation_intent_sha256) || '}' || ',' ||
        '{"name":"billing_match_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_match_id::text) || '}' || ',' ||
        '{"name":"billing_match_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_match_version) || '}' || ',' ||
        '{"name":"billing_match_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_match_sha256) || '}' || ',' ||
        '{"name":"billing_match_status","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_match_status) || '}' || ',' ||
        '{"name":"billing_cost_resolution_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_cost_resolution_id::text) || '}' || ',' ||
        '{"name":"billing_cost_resolution_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.billing_cost_resolution_version) || '}' || ',' ||
        '{"name":"billing_cost_resolution_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.billing_cost_resolution_sha256) || '}' || ',' ||
        '{"name":"billing_effective_cost_basis","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_effective_cost_basis) || '}' || ',' ||
        '{"name":"billing_status","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.billing_status) || '}' || ']';
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_subject_json_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_subject_json_v1(dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_json_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_subject_preimage_v1(p_row dayu_platform.human_decision_safety_incident_receipts)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_subject_preimage_v1$BEGIN
    -- 参数：完整row80固定typed subject；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('DAYU_SAFETY_INCIDENT_SUBJECT_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to(dayu_platform.knowledge_incident_subject_json_v1(p_row), 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_subject_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(p_head dayu_platform.human_decision_safety_incident_heads, p_prior dayu_platform.human_decision_safety_incident_commits, p_event dayu_platform.human_decision_safety_incident_receipts)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_manifest_preimage_v1$BEGIN
    -- 参数：固定S/完整prior anchor/当前完整事件；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('INCIDENT_MANIFEST_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to('[' ||
        '{"name":"prior_incident_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_prior.incident_manifest_root_sha256) || '}' || ',' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_head.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_head.experiment_config_sha256) || '}' || ',' ||
        '{"name":"incident_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_event.incident_id::text) || '}' || ',' ||
        '{"name":"incident_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_event.incident_version) || '}' || ',' ||
        '{"name":"incident_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_event.incident_sha256) || '}' || ']', 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_manifest_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_commit_preimage_v1(p_head dayu_platform.human_decision_safety_incident_heads, p_prior dayu_platform.human_decision_safety_incident_commits, p_event dayu_platform.human_decision_safety_incident_receipts)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_commit_preimage_v1$BEGIN
    -- 参数：固定S/prior/当前root和完整event tuple；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('INCIDENT_COMMIT_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to('[' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_head.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_head.experiment_config_sha256) || '}' || ',' ||
        '{"name":"incident_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_prior.incident_commit_ordinal + 1) || '}' || ',' ||
        '{"name":"prior_incident_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_prior.incident_commit_ordinal) || '}' || ',' ||
        '{"name":"prior_incident_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_prior.incident_manifest_root_sha256) || '}' || ',' ||
        '{"name":"prior_incident_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_prior.incident_commit_sha256) || '}' || ',' ||
        '{"name":"incident_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_incident_manifest_preimage_v1(p_head,p_prior,p_event)), 'hex')::bpchar) || '}' || ',' ||
        '{"name":"incident_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_event.incident_id::text) || '}' || ',' ||
        '{"name":"incident_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_event.incident_version) || '}' || ',' ||
        '{"name":"incident_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_event.incident_sha256) || '}' || ']', 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_commit_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts) FROM dayu_platform_audit;

REVOKE ALL ON FUNCTION
    dayu_platform.knowledge_q080_content_json_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_subject_json_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,
        dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,
        dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts)
    FROM dayu_platform_system_executor;

-- Historical reads are bounded only by the immutable Q81 locator. Q80's
-- original validated FKs bind the exact typed authority in each branch.
CREATE FUNCTION dayu_platform._read_brief_safety_incident_items_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.human_decision_safety_incident_commits
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    scope dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    step dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    prior dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_receipts%ROWTYPE;
    root_sha character(64);
    commit_sha character(64);
    invalid constant text:='SAFETY_INCIDENT_KNOWLEDGE_CUTOFF_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_INCIDENT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version)=('SEALED',2) AND s.cost_set_state='SEALED'
      AND isfinite(s.cut_sealed_at) AND isfinite(s.sealed_at) AND s.sealed_at>=s.cut_sealed_at;
    IF common IS DISTINCT FROM p_common
       OR ROW(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
          IS DISTINCT FROM ROW(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
       OR (p_cut.incident_commit_ordinal>=0 AND isfinite(p_cut.created_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    scope.tenant_id:=common.tenant_id;
    scope.experiment_id:=common.experiment_id;
    scope.experiment_version:=common.experiment_version;
    scope.experiment_config_sha256:=common.experiment_config_sha256;

    FOR step IN
        SELECT x.* FROM dayu_platform.human_decision_safety_incident_commits x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
            =(scope.tenant_id,scope.experiment_id,scope.experiment_version,scope.experiment_config_sha256)
          AND x.incident_commit_ordinal<=p_cut.incident_commit_ordinal
        ORDER BY x.incident_commit_ordinal
    LOOP
        IF (step.incident_commit_ordinal=coalesce(prior.incident_commit_ordinal+1,0)
            AND isfinite(step.created_at)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF step.incident_commit_ordinal=0 THEN
            IF num_nonnulls(step.prior_incident_commit_ordinal,step.prior_incident_manifest_root_sha256,
                   step.prior_incident_commit_sha256,step.incident_id,step.incident_version,step.incident_sha256)<>0 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            root_sha:=encode(sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(scope)),'hex');
            commit_sha:=encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(scope)),'hex');
        ELSE
            SELECT r.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_receipts r
            WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.incident_commit_ordinal,
                   r.incident_manifest_root_sha256,r.incident_commit_sha256,r.incident_id,r.incident_version,r.incident_sha256)
                =(step.tenant_id,step.experiment_id,step.experiment_version,step.experiment_config_sha256,
                  step.incident_commit_ordinal,step.incident_manifest_root_sha256,step.incident_commit_sha256,
                  step.incident_id,step.incident_version,step.incident_sha256);
            IF ROW(step.prior_incident_commit_ordinal,step.prior_incident_manifest_root_sha256,step.prior_incident_commit_sha256)
                IS DISTINCT FROM ROW(prior.incident_commit_ordinal,prior.incident_manifest_root_sha256,prior.incident_commit_sha256)
               OR (incident.incident_state='OPEN' AND incident.incident_version=1
                   AND isfinite(incident.observed_at) AND isfinite(incident.created_at)) IS NOT TRUE
               OR incident.incident_subject_sha256::text IS DISTINCT FROM
                  encode(sha256(dayu_platform.knowledge_incident_subject_preimage_v1(incident)),'hex')
               OR incident.incident_sha256::text IS DISTINCT FROM
                  encode(sha256(dayu_platform.knowledge_incident_content_preimage_v1(incident)),'hex') THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            root_sha:=encode(sha256(dayu_platform.knowledge_incident_manifest_preimage_v1(scope,prior,incident)),'hex');
            commit_sha:=encode(sha256(dayu_platform.knowledge_incident_commit_preimage_v1(scope,prior,incident)),'hex');
            RETURN NEXT jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,
                (to_jsonb(common)-'created_at')||jsonb_build_object(
                    'source_kind','SAFETY_INCIDENT',
                    'source_sha256',dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_SAFETY_INCIDENT_SOURCE_V1',
                        jsonb_build_array(common.tenant_id,common.experiment_id,common.experiment_version,
                            common.experiment_config_sha256,common.outcome_snapshot_id,common.outcome_snapshot_version,
                            common.outcome_snapshot_sha256,common.horizon_id,
                            dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
                            common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version,
                            common.evaluation_policy_sha256,p_cut.incident_commit_ordinal,
                            p_cut.incident_manifest_root_sha256,p_cut.incident_commit_sha256,
                            incident.incident_id,incident.incident_version,incident.incident_kind,incident.incident_state,
                            step.incident_commit_ordinal,root_sha,commit_sha,incident.incident_sha256)),
                    'si_incident_id',incident.incident_id,'si_incident_version',incident.incident_version,
                    'si_incident_kind',incident.incident_kind,'si_incident_state',incident.incident_state,
                    'si_incident_commit_ordinal',step.incident_commit_ordinal,'si_incident_manifest_root_sha256',root_sha,
                    'si_incident_commit_sha256',commit_sha,'si_incident_sha256',incident.incident_sha256));
        END IF;
        IF ROW(step.incident_manifest_root_sha256,step.incident_commit_sha256) IS DISTINCT FROM ROW(root_sha,commit_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        prior:=step;
    END LOOP;
    IF prior IS DISTINCT FROM p_cut OR (SELECT count(*)
        FROM dayu_platform.human_decision_safety_incident_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
            =(scope.tenant_id,scope.experiment_id,scope.experiment_version,scope.experiment_config_sha256)
          AND r.incident_commit_ordinal<=p_cut.incident_commit_ordinal) IS DISTINCT FROM p_cut.incident_commit_ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Fresh O42 sealing calls this after capturing Q79. O42 replay uses only its
-- retained Q81 key and never invokes the Q82 lock path.
CREATE FUNCTION dayu_platform._capture_brief_incident_cut_v1(p_common dayu_platform.common_outcome_snapshots)
RETURNS dayu_platform.human_decision_safety_incident_commits
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    locked dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    cut dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    invalid constant text:='SAFETY_INCIDENT_KNOWLEDGE_CUTOFF_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_INCIDENT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version)=('SEALED',2) AND s.cost_set_state='SEALED'
      AND isfinite(s.cut_sealed_at) AND isfinite(s.sealed_at) AND s.sealed_at>=s.cut_sealed_at;
    IF common IS DISTINCT FROM p_common THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT h.* INTO STRICT locked FROM dayu_platform.human_decision_safety_incident_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
    FOR SHARE;
    SELECT c.* INTO STRICT cut FROM dayu_platform.human_decision_safety_incident_commits c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.incident_commit_ordinal,
           c.incident_manifest_root_sha256,c.incident_commit_sha256)
        =(locked.tenant_id,locked.experiment_id,locked.experiment_version,locked.experiment_config_sha256,
          locked.head_incident_commit_ordinal,locked.head_incident_manifest_root_sha256,locked.head_incident_commit_sha256);
    IF locked.row_version IS DISTINCT FROM cut.incident_commit_ordinal
       OR (isfinite(locked.updated_at) AND locked.updated_at>=cut.created_at) IS NOT TRUE
       OR EXISTS (
          SELECT 1 FROM dayu_platform.human_decision_safety_incident_commits c
          WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256)
              =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256)
            AND c.incident_commit_ordinal>cut.incident_commit_ordinal
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._read_brief_safety_incident_items_v1(common,cut);
    RETURN cut;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_safety_incident_items_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.human_decision_safety_incident_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._capture_brief_incident_cut_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_safety_incident_items_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.human_decision_safety_incident_commits),
    dayu_platform._capture_brief_incident_cut_v1(dayu_platform.common_outcome_snapshots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

GRANT SELECT ON dayu_platform.human_decision_safety_incident_receipts TO dayu_platform_function_owner;
-- Row locking requires UPDATE on at least one column. The capture writes none.
GRANT UPDATE (row_version) ON dayu_platform.human_decision_safety_incident_heads TO dayu_platform_function_owner;
