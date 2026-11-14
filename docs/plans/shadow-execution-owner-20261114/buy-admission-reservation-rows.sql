-- 首笔正额 BUY 的原生 Q18/Q43/Q73 规划。原 G04 预投影与 v5 实际行摘要使用不同读取集。
-- 依赖 v5 前像字段编码与 Q18 摘要候选。调用者按原父链执行写入；本文件无 DML。

CREATE FUNCTION dayu_shadow_execution._buy_admission_cash_resource_hash_v1(p_row dayu_platform.shadow_cash_accounts)
RETURNS char(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_RESOURCE_IDENTITY_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.arm_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_row.arm_code::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('resource_kind','varchar(8)',dayu_platform.knowledge_text_json_v1('CASH'::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('cash_account_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.cash_account_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('cash_currency','char(3)',dayu_platform.knowledge_bpchar_json_v1(p_row.currency)),
        dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_id','uuid','null'),
        dayu_shadow_execution._admission_pre_e_entry_v5('position_security_id','uuid','null'),
        dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_creation_sha256','char(64)','null')),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_admission_receipt_hash_v1(p_row dayu_platform.shadow_admission_receipts)
RETURNS char(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_RECEIPT_FULL_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.decision_batch_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.decision_batch_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.decision_batch_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.arm_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_row.arm_code::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.unit_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.unit_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.unit_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.candidate_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.security_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.execution_window_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('effect_kind','varchar(24)',dayu_platform.knowledge_text_json_v1(p_row.effect_kind::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('effect_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_row.effect_ordinal)),
        dayu_shadow_execution._admission_pre_e_entry_v5('proposal_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.proposal_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('proposal_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.proposal_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('proposal_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.proposal_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('risk_verdict_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.risk_verdict_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('verdict_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.verdict_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('current_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.current_quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('accepted_target_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.accepted_target_quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('accepted_delta_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.accepted_delta_quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('side','varchar(4)',dayu_platform.knowledge_text_json_v1(p_row.side::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('ordered_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.ordered_quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('lot_size','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.lot_size)),
        dayu_shadow_execution._admission_pre_e_entry_v5('expected_reservation_member_count','integer',dayu_platform.knowledge_int4_json_v1(p_row.expected_reservation_member_count)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_manifest_root_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_manifest_root_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('admission_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.admission_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('effect_key_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.effect_key_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('execution_effect_bundle_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.execution_effect_bundle_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('effect_bundle_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.effect_bundle_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('effect_bundle_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.effect_bundle_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('created_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_row.created_at))),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_admission_member_hash_v1(p_row dayu_platform.shadow_admission_reservation_memberships)
RETURNS char(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_MEMBER_FULL_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.decision_batch_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.decision_batch_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.decision_batch_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.arm_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_row.arm_code::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.unit_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.unit_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.unit_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.candidate_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.security_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.execution_window_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('admission_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.admission_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('admission_effect_key_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.admission_effect_key_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_manifest_root_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_manifest_root_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('membership_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_row.membership_ordinal)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_purpose','varchar(32)',dayu_platform.knowledge_text_json_v1(p_row.reservation_purpose::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('resource_kind','varchar(8)',dayu_platform.knowledge_text_json_v1(p_row.resource_kind::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('required_amount','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.required_amount)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.reservation_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_effect_key_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_effect_key_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_resource_kind','varchar(8)',dayu_platform.knowledge_text_json_v1(p_row.reservation_resource_kind::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_resource_identity_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_resource_identity_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_creation_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_creation_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_projection_receipt_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.reservation_projection_receipt_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_projection_receipt_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.reservation_projection_receipt_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_observed_row_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.reservation_observed_row_version)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_observed_projection_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_observed_projection_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_projection_receipt_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_projection_receipt_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_cash_account_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.reservation_cash_account_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_cash_currency','char(3)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_cash_currency)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_position_lot_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.reservation_position_lot_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_position_security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.reservation_position_security_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('reservation_position_lot_creation_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_position_lot_creation_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('created_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_row.created_at))),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_admission_reservation_delta_v1(
    e dayu_platform.execution_effect_bundles,r dayu_platform.shadow_reservations,
    m dayu_platform.shadow_admission_reservation_memberships
) RETURNS json
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT pg_catalog.json_build_object(
      'member',pg_catalog.json_build_object(
        'admission_effect_key_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.admission_effect_key_sha256))::json,
        'admission_id',(dayu_platform.knowledge_text_json_v1(m.admission_id::text))::json,
        'arm_code',(dayu_platform.knowledge_text_json_v1(m.arm_code))::json,
        'arm_id',(dayu_platform.knowledge_text_json_v1(m.arm_id::text))::json,
        'candidate_id',(dayu_platform.knowledge_text_json_v1(m.candidate_id::text))::json,
        'created_at',((CASE WHEN m.created_at IS NULL THEN 'null' ELSE dayu_platform.fee_timestamp_json_v1(m.created_at) END))::json,
        'decision_batch_id',(dayu_platform.knowledge_text_json_v1(m.decision_batch_id::text))::json,
        'decision_batch_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.decision_batch_sha256))::json,
        'decision_batch_version',(dayu_platform.knowledge_int8_json_v1(m.decision_batch_version))::json,
        'execution_window_id',(dayu_platform.knowledge_text_json_v1(m.execution_window_id::text))::json,
        'experiment_config_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.experiment_config_sha256))::json,
        'experiment_id',(dayu_platform.knowledge_text_json_v1(m.experiment_id::text))::json,
        'experiment_version',(dayu_platform.knowledge_int8_json_v1(m.experiment_version))::json,
        'membership_ordinal',(dayu_platform.knowledge_int4_json_v1(m.membership_ordinal))::json,
        'portfolio_id',(dayu_platform.knowledge_text_json_v1(m.portfolio_id::text))::json,
        'portfolio_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.portfolio_sha256))::json,
        'portfolio_version',(dayu_platform.knowledge_int8_json_v1(m.portfolio_version))::json,
        'required_amount',(dayu_platform.knowledge_numeric_json_v1(m.required_amount))::json,
        'reservation_cash_account_id',(dayu_platform.knowledge_text_json_v1(m.reservation_cash_account_id::text))::json,
        'reservation_cash_currency',(dayu_platform.knowledge_bpchar_json_v1(m.reservation_cash_currency))::json,
        'reservation_effect_key_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.reservation_effect_key_sha256))::json,
        'reservation_id',(dayu_platform.knowledge_text_json_v1(m.reservation_id::text))::json,
        'reservation_observed_row_version',(dayu_platform.knowledge_int8_json_v1(m.reservation_observed_row_version))::json,
        'reservation_position_lot_creation_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.reservation_position_lot_creation_sha256))::json,
        'reservation_position_lot_id',(dayu_platform.knowledge_text_json_v1(m.reservation_position_lot_id::text))::json,
        'reservation_position_security_id',(dayu_platform.knowledge_text_json_v1(m.reservation_position_security_id::text))::json,
        'reservation_projection_receipt_id',(dayu_platform.knowledge_text_json_v1(m.reservation_projection_receipt_id::text))::json,
        'reservation_projection_receipt_version',(dayu_platform.knowledge_int8_json_v1(m.reservation_projection_receipt_version))::json,
        'reservation_purpose',(dayu_platform.knowledge_text_json_v1(m.reservation_purpose))::json,
        'reservation_resource_identity_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.reservation_resource_identity_sha256))::json,
        'reservation_resource_kind',(dayu_platform.knowledge_text_json_v1(m.reservation_resource_kind))::json,
        'resource_kind',(dayu_platform.knowledge_text_json_v1(m.resource_kind))::json,
        'security_id',(dayu_platform.knowledge_text_json_v1(m.security_id::text))::json,
        'tenant_id',(dayu_platform.knowledge_text_json_v1(m.tenant_id::text))::json,
        'unit_id',(dayu_platform.knowledge_text_json_v1(m.unit_id::text))::json,
        'unit_sha256',(dayu_platform.knowledge_bpchar_json_v1(m.unit_sha256))::json,
        'unit_version',(dayu_platform.knowledge_int8_json_v1(m.unit_version))::json),
      'reservation_identity',pg_catalog.json_build_object(
        'arm_code',(dayu_platform.knowledge_text_json_v1(r.arm_code))::json,
        'arm_id',(dayu_platform.knowledge_text_json_v1(r.arm_id::text))::json,
        'candidate_id',(dayu_platform.knowledge_text_json_v1(r.candidate_id::text))::json,
        'cash_account_id',(dayu_platform.knowledge_text_json_v1(r.cash_account_id::text))::json,
        'cash_currency',(dayu_platform.knowledge_bpchar_json_v1(r.cash_currency))::json,
        'created_at',((CASE WHEN r.created_at IS NULL THEN 'null' ELSE dayu_platform.fee_timestamp_json_v1(r.created_at) END))::json,
        'created_candidate_id',(dayu_platform.knowledge_text_json_v1(r.created_candidate_id::text))::json,
        'created_decision_batch_id',(dayu_platform.knowledge_text_json_v1(r.created_decision_batch_id::text))::json,
        'created_decision_batch_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.created_decision_batch_sha256))::json,
        'created_decision_batch_version',(dayu_platform.knowledge_int8_json_v1(r.created_decision_batch_version))::json,
        'created_effect_bundle_id',(dayu_platform.knowledge_text_json_v1(r.created_effect_bundle_id::text))::json,
        'created_effect_bundle_version',(dayu_platform.knowledge_int8_json_v1(r.created_effect_bundle_version))::json,
        'created_effect_kind',(dayu_platform.knowledge_text_json_v1(r.created_effect_kind))::json,
        'created_effect_ordinal',(dayu_platform.knowledge_int4_json_v1(r.created_effect_ordinal))::json,
        'created_execution_window_id',(dayu_platform.knowledge_text_json_v1(r.created_execution_window_id::text))::json,
        'created_security_id',(dayu_platform.knowledge_text_json_v1(r.created_security_id::text))::json,
        'created_unit_id',(dayu_platform.knowledge_text_json_v1(r.created_unit_id::text))::json,
        'created_unit_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.created_unit_sha256))::json,
        'created_unit_version',(dayu_platform.knowledge_int8_json_v1(r.created_unit_version))::json,
        'decision_batch_id',(dayu_platform.knowledge_text_json_v1(r.decision_batch_id::text))::json,
        'decision_batch_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.decision_batch_sha256))::json,
        'decision_batch_version',(dayu_platform.knowledge_int8_json_v1(r.decision_batch_version))::json,
        'effect_key_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.effect_key_sha256))::json,
        'execution_window_id',(dayu_platform.knowledge_text_json_v1(r.execution_window_id::text))::json,
        'experiment_config_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.experiment_config_sha256))::json,
        'experiment_id',(dayu_platform.knowledge_text_json_v1(r.experiment_id::text))::json,
        'experiment_version',(dayu_platform.knowledge_int8_json_v1(r.experiment_version))::json,
        'initial_amount',(dayu_platform.knowledge_numeric_json_v1(r.initial_amount))::json,
        'portfolio_id',(dayu_platform.knowledge_text_json_v1(r.portfolio_id::text))::json,
        'portfolio_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.portfolio_sha256))::json,
        'portfolio_version',(dayu_platform.knowledge_int8_json_v1(r.portfolio_version))::json,
        'position_lot_creation_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.position_lot_creation_sha256))::json,
        'position_lot_id',(dayu_platform.knowledge_text_json_v1(r.position_lot_id::text))::json,
        'position_security_id',(dayu_platform.knowledge_text_json_v1(r.position_security_id::text))::json,
        'reservation_id',(dayu_platform.knowledge_text_json_v1(r.reservation_id::text))::json,
        'reservation_purpose',(dayu_platform.knowledge_text_json_v1(r.reservation_purpose))::json,
        'resource_identity_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.resource_identity_sha256))::json,
        'resource_kind',(dayu_platform.knowledge_text_json_v1(r.resource_kind))::json,
        'security_id',(dayu_platform.knowledge_text_json_v1(r.security_id::text))::json,
        'tenant_id',(dayu_platform.knowledge_text_json_v1(r.tenant_id::text))::json,
        'unit_id',(dayu_platform.knowledge_text_json_v1(r.unit_id::text))::json,
        'unit_sha256',(dayu_platform.knowledge_bpchar_json_v1(r.unit_sha256))::json,
        'unit_version',(dayu_platform.knowledge_int8_json_v1(r.unit_version))::json),
      'before',NULL,'after',pg_catalog.json_build_object(
        'filled',dayu_platform.knowledge_numeric_json_v1(r.filled_amount)::json,
        'released',dayu_platform.knowledge_numeric_json_v1(r.released_amount)::json,
        'remaining',dayu_platform.knowledge_numeric_json_v1(r.remaining_amount)::json,
        'state',r.state,'row_version',r.row_version,'closed_at',NULL),
      'source_kind','ADMISSION','source',pg_catalog.json_build_object(
        'operation',pg_catalog.json_build_object(
        'arm_code',(dayu_platform.knowledge_text_json_v1(e.arm_code))::json,
        'arm_id',(dayu_platform.knowledge_text_json_v1(e.arm_id::text))::json,
        'candidate_id',(dayu_platform.knowledge_text_json_v1(e.candidate_id::text))::json,
        'decision_batch_id',(dayu_platform.knowledge_text_json_v1(e.decision_batch_id::text))::json,
        'decision_batch_sha256',(dayu_platform.knowledge_bpchar_json_v1(e.decision_batch_sha256))::json,
        'decision_batch_version',(dayu_platform.knowledge_int8_json_v1(e.decision_batch_version))::json,
        'effect_bundle_version',(dayu_platform.knowledge_int8_json_v1(e.effect_bundle_version))::json,
        'effect_kind',(dayu_platform.knowledge_text_json_v1(e.effect_kind))::json,
        'effect_ordinal',(dayu_platform.knowledge_int4_json_v1(e.effect_ordinal))::json,
        'execution_effect_bundle_id',(dayu_platform.knowledge_text_json_v1(e.execution_effect_bundle_id::text))::json,
        'execution_window_id',(dayu_platform.knowledge_text_json_v1(e.execution_window_id::text))::json,
        'experiment_config_sha256',(dayu_platform.knowledge_bpchar_json_v1(e.experiment_config_sha256))::json,
        'experiment_id',(dayu_platform.knowledge_text_json_v1(e.experiment_id::text))::json,
        'experiment_version',(dayu_platform.knowledge_int8_json_v1(e.experiment_version))::json,
        'portfolio_id',(dayu_platform.knowledge_text_json_v1(e.portfolio_id::text))::json,
        'portfolio_sha256',(dayu_platform.knowledge_bpchar_json_v1(e.portfolio_sha256))::json,
        'portfolio_version',(dayu_platform.knowledge_int8_json_v1(e.portfolio_version))::json,
        'security_id',(dayu_platform.knowledge_text_json_v1(e.security_id::text))::json,
        'tenant_id',(dayu_platform.knowledge_text_json_v1(e.tenant_id::text))::json,
        'unit_id',(dayu_platform.knowledge_text_json_v1(e.unit_id::text))::json,
        'unit_sha256',(dayu_platform.knowledge_bpchar_json_v1(e.unit_sha256))::json,
        'unit_version',(dayu_platform.knowledge_int8_json_v1(e.unit_version))::json),
        'source_child_ordinal',0,'member_ordinal',0,'original_effect',NULL),
      'consumed_delta','0','released_delta','0')
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(
    p_effect dayu_platform.execution_effect_bundles,p_risk dayu_platform.risk_verdicts,
    p_cash dayu_platform.shadow_cash_accounts,p_intent_root char(64),p_resource_sha256 char(64),p_amount numeric
) RETURNS TABLE (
    reservation_shell dayu_platform.shadow_reservations,admission_shell dayu_platform.shadow_admission_receipts,
    member_shell dayu_platform.shadow_admission_reservation_memberships,reservation_delta json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    scope_identity jsonb;
    effect_lineage jsonb;
    actual_risk dayu_platform.risk_verdicts%ROWTYPE;
    invalid constant text:='SHADOW_BUY_ADMISSION_RESERVATION_ROWS_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_effect.tenant_id);
    IF (p_intent_root COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.effect_kind='ADMISSION' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
        AND p_effect.economic_commit_ordinal=2 AND pg_catalog.isfinite(p_effect.created_at)
        AND p_effect.expected_admission_reservation_membership_count=1 AND p_effect.expected_reservation_delta_count=1
        AND p_effect.effect_key_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_OPERATION_KEY_V5',pg_catalog.convert_to(p_intent_root::text,'UTF8'))
        AND p_effect.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||p_intent_root::text,'UTF8'))
        AND p_risk.verdict='ACCEPT' AND p_risk.accepted_delta_quantity>0 AND p_risk.lot_size>0
        AND p_risk.accepted_target_quantity=p_risk.current_quantity+p_risk.accepted_delta_quantity
        AND pg_catalog.mod(p_risk.accepted_delta_quantity,p_risk.lot_size)=0
        AND p_amount>0 AND p_amount<1e26::numeric AND p_amount=pg_catalog.trunc(p_amount)
        AND p_cash.cash_account_id IS NOT NULL AND p_cash.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_cash.balance_minor-p_cash.reserved_minor>=p_amount
        AND p_resource_sha256=dayu_shadow_execution._buy_admission_cash_resource_hash_v1(p_cash)
        AND ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
                p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256)
          = ROW(p_cash.tenant_id,p_cash.experiment_id,p_cash.experiment_version,p_cash.experiment_config_sha256,
                p_cash.arm_id,p_cash.arm_code,p_cash.portfolio_id,p_cash.portfolio_version,p_cash.portfolio_sha256)
        AND ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
                p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
                p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
                p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
                p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,p_effect.risk_verdict_id,p_effect.verdict_sha256)
          = ROW(p_risk.tenant_id,p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
                p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256,
                p_risk.decision_batch_id,p_risk.decision_batch_version,p_risk.decision_batch_sha256,
                p_risk.unit_id,p_risk.unit_version,p_risk.unit_sha256,p_risk.candidate_id,p_risk.security_id,
                p_risk.proposal_id,p_risk.proposal_version,p_risk.proposal_sha256,p_risk.risk_verdict_id,p_risk.verdict_sha256)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT actual_risk FROM dayu_platform.risk_verdicts r
    WHERE (r.tenant_id,r.risk_verdict_id)=(p_risk.tenant_id,p_risk.risk_verdict_id);
    IF actual_risk IS DISTINCT FROM p_risk THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    scope_identity:=pg_catalog.jsonb_build_object(
        'tenant_id',p_effect.tenant_id,'experiment_id',p_effect.experiment_id,'experiment_version',p_effect.experiment_version,
        'experiment_config_sha256',p_effect.experiment_config_sha256,'arm_id',p_effect.arm_id,'arm_code',p_effect.arm_code,
        'portfolio_id',p_effect.portfolio_id,'portfolio_version',p_effect.portfolio_version,'portfolio_sha256',p_effect.portfolio_sha256,
        'decision_batch_id',p_effect.decision_batch_id,'decision_batch_version',p_effect.decision_batch_version,
        'decision_batch_sha256',p_effect.decision_batch_sha256,'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,
        'unit_sha256',p_effect.unit_sha256,'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,
        'execution_window_id',p_effect.execution_window_id,'created_at',p_effect.created_at);
    SELECT pg_catalog.jsonb_object_agg(prefix.name||f.key,f.value)
    INTO effect_lineage
    FROM pg_catalog.jsonb_each(pg_catalog.jsonb_build_object(
        'decision_batch_id',p_effect.decision_batch_id,'decision_batch_version',p_effect.decision_batch_version,
        'decision_batch_sha256',p_effect.decision_batch_sha256,'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,
        'unit_sha256',p_effect.unit_sha256,'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,
        'execution_window_id',p_effect.execution_window_id,'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
        'effect_bundle_id',p_effect.execution_effect_bundle_id,'effect_bundle_version',p_effect.effect_bundle_version,
        'effect_bundle_sha256',p_effect.effect_bundle_sha256)) AS f
    CROSS JOIN (VALUES ('created_'),('last_')) AS prefix(name);

    reservation_shell:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_reservations,
        scope_identity||effect_lineage||pg_catalog.jsonb_build_object(
            'reservation_id',dayu_platform._economic_uuid_v1_internal(
                pg_catalog.convert_to('ADMISSION_RESERVATION_V5:'||p_intent_root::text||':0','UTF8')),
            'effect_key_sha256',p_effect.effect_key_sha256,'resource_kind','CASH','reservation_purpose','BUY_CASH_CEILING',
            'cash_account_id',p_cash.cash_account_id,'cash_currency',p_cash.currency,'resource_identity_sha256',p_resource_sha256,
            'initial_amount',p_amount,'filled_amount',0,'released_amount',0,'remaining_amount',p_amount,'state','HELD','row_version',1));

    admission_shell:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_admission_receipts,
        scope_identity||pg_catalog.jsonb_build_object(
            'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
            'proposal_id',p_effect.proposal_id,'proposal_version',p_effect.proposal_version,'proposal_sha256',p_effect.proposal_sha256,
            'risk_verdict_id',p_effect.risk_verdict_id,'verdict_sha256',p_effect.verdict_sha256,
            'current_quantity',p_risk.current_quantity,'accepted_target_quantity',p_risk.accepted_target_quantity,
            'accepted_delta_quantity',p_risk.accepted_delta_quantity,'side','BUY','ordered_quantity',p_risk.accepted_delta_quantity,
            'lot_size',p_risk.lot_size,'expected_reservation_member_count',1,'reservation_manifest_root_sha256',p_intent_root,
            'admission_id',dayu_platform._economic_uuid_v1_internal(
                pg_catalog.convert_to('ADMISSION_RECEIPT_V5:'||p_intent_root::text,'UTF8')),
            'effect_key_sha256',p_effect.effect_key_sha256,'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,
            'effect_bundle_version',p_effect.effect_bundle_version,'effect_bundle_sha256',p_effect.effect_bundle_sha256));

    member_shell:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_admission_reservation_memberships,
        scope_identity||pg_catalog.jsonb_build_object(
            'admission_id',admission_shell.admission_id,'admission_effect_key_sha256',admission_shell.effect_key_sha256,
            'reservation_manifest_root_sha256',p_intent_root,'membership_ordinal',0,
            'reservation_purpose',reservation_shell.reservation_purpose,'resource_kind',reservation_shell.resource_kind,
            'required_amount',p_amount,'reservation_id',reservation_shell.reservation_id,
            'reservation_effect_key_sha256',reservation_shell.effect_key_sha256,
            'reservation_resource_kind',reservation_shell.resource_kind,'reservation_resource_identity_sha256',p_resource_sha256,
            'reservation_projection_receipt_id',dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(
                p_effect.effect_key_sha256::text||':RESERVATION:'||reservation_shell.reservation_id::text||':1','UTF8')),
            'reservation_projection_receipt_version',1,'reservation_observed_row_version',1,
            'reservation_cash_account_id',p_cash.cash_account_id,'reservation_cash_currency',p_cash.currency));
    reservation_delta:=dayu_shadow_execution._buy_admission_reservation_delta_v1(
        p_effect,reservation_shell,member_shell);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_actual_buy_admission_effect_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored dayu_platform.execution_effect_bundles%ROWTYPE;
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_effect.tenant_id);
    SELECT e.* INTO stored FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
        = (p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    IF NOT FOUND OR stored IS DISTINCT FROM p_effect
       OR p_effect.effect_kind IS DISTINCT FROM 'ADMISSION' OR p_effect.effect_ordinal IS DISTINCT FROM 0
       OR p_effect.effect_bundle_version IS DISTINCT FROM 1
       OR p_effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_EFFECT_BUNDLE_SOURCE_V1',
           pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_RESERVATION_EFFECT_INVALID';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(
    p_effect dayu_platform.execution_effect_bundles,p_risk dayu_platform.risk_verdicts,
    p_cash dayu_platform.shadow_cash_accounts,p_intent_root char(64),p_resource_sha256 char(64),p_amount numeric
) RETURNS TABLE (reservation dayu_platform.shadow_reservations,admission dayu_platform.shadow_admission_receipts,reservation_delta json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned record;
    manifest json;
    retained_delta json;
BEGIN
    PERFORM dayu_shadow_execution._assert_actual_buy_admission_effect_v1(p_effect);
    SELECT * INTO STRICT planned FROM dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(
        p_effect,p_risk,p_cash,p_intent_root,p_resource_sha256,p_amount);
    SELECT (r.reservation).* INTO STRICT reservation
    FROM dayu_shadow_execution._seal_buy_admission_reservation_v1(planned.reservation_shell) AS r;
    admission:=planned.admission_shell;
    admission.admission_fingerprint:=dayu_shadow_execution._buy_admission_receipt_hash_v1(admission);
    reservation_delta:=planned.reservation_delta;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes);
    retained_delta:=manifest->'families'->'reservation_deltas'->0->'detail'->'delta';
    IF retained_delta IS NULL OR dayu_platform.encode_pg_retained_json_value_v1(retained_delta,1)
       IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(reservation_delta,1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_RESERVATION_DELTA_INVALID';
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._seal_buy_admission_member_row_v1(
    p_effect dayu_platform.execution_effect_bundles,p_admission dayu_platform.shadow_admission_receipts,
    p_reservation dayu_platform.shadow_reservations,p_observation dayu_platform.shadow_projection_receipts
) RETURNS dayu_platform.shadow_admission_reservation_memberships
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    actual_reservation dayu_platform.shadow_reservations%ROWTYPE;
    actual_observation dayu_platform.shadow_projection_receipts%ROWTYPE;
    unhashed_reservation dayu_platform.shadow_reservations%ROWTYPE;
    checked_reservation dayu_platform.shadow_reservations%ROWTYPE;
    member_row dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    manifest json;
    retained_delta json;
    invalid constant text:='SHADOW_BUY_ADMISSION_MEMBER_INVALID';
BEGIN
    PERFORM dayu_shadow_execution._assert_actual_buy_admission_effect_v1(p_effect);
    SELECT a.* INTO STRICT actual_admission FROM dayu_platform.shadow_admission_receipts a
    WHERE (a.tenant_id,a.admission_id)=(p_effect.tenant_id,p_admission.admission_id);
    SELECT r.* INTO STRICT actual_reservation FROM dayu_platform.shadow_reservations r
    WHERE (r.tenant_id,r.reservation_id)=(p_effect.tenant_id,p_reservation.reservation_id);
    SELECT q.* INTO STRICT actual_observation FROM dayu_platform.shadow_projection_receipts q
    WHERE (q.tenant_id,q.projection_receipt_id,q.projection_receipt_version)
        = (p_effect.tenant_id,p_observation.projection_receipt_id,p_observation.projection_receipt_version);

    unhashed_reservation:=p_reservation;
    unhashed_reservation.reservation_creation_sha256:=NULL;
    unhashed_reservation.projection_sha256:=NULL;
    SELECT (r.reservation).* INTO STRICT checked_reservation
    FROM dayu_shadow_execution._seal_buy_admission_reservation_v1(unhashed_reservation) r;
    IF ROW(actual_admission,actual_reservation,actual_observation)
         IS DISTINCT FROM ROW(p_admission,p_reservation,p_observation)
       OR checked_reservation IS DISTINCT FROM p_reservation
       OR p_admission.admission_fingerprint IS DISTINCT FROM dayu_shadow_execution._buy_admission_receipt_hash_v1(p_admission)
       OR p_admission.effect_key_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_OPERATION_KEY_V5',pg_catalog.convert_to(p_admission.reservation_manifest_root_sha256::text,'UTF8'))
       OR p_effect.execution_effect_bundle_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||p_admission.reservation_manifest_root_sha256::text,'UTF8'))
       OR p_admission.admission_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_RECEIPT_V5:'||p_admission.reservation_manifest_root_sha256::text,'UTF8'))
       OR p_reservation.reservation_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_RESERVATION_V5:'||p_admission.reservation_manifest_root_sha256::text||':0','UTF8'))
       OR p_observation.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(p_observation),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF (ROW(p_admission.experiment_id,p_admission.experiment_version,p_admission.experiment_config_sha256,
            p_admission.arm_id,p_admission.arm_code,p_admission.portfolio_id,p_admission.portfolio_version,p_admission.portfolio_sha256,
            p_admission.decision_batch_id,p_admission.decision_batch_version,p_admission.decision_batch_sha256,
            p_admission.unit_id,p_admission.unit_version,p_admission.unit_sha256,p_admission.candidate_id,p_admission.security_id,
            p_admission.execution_window_id,p_admission.created_at,p_admission.effect_kind,p_admission.effect_ordinal,
            p_admission.execution_effect_bundle_id,p_admission.effect_bundle_version,p_admission.effect_bundle_sha256,
            p_admission.effect_key_sha256,p_admission.proposal_id,p_admission.proposal_version,p_admission.proposal_sha256,
            p_admission.risk_verdict_id,p_admission.verdict_sha256)
        = ROW(p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
              p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
              p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
              p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
              p_effect.execution_window_id,p_effect.created_at,p_effect.effect_kind,p_effect.effect_ordinal,
              p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,
              p_effect.effect_key_sha256,p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,
              p_effect.risk_verdict_id,p_effect.verdict_sha256)
        AND p_admission.side='BUY' AND p_admission.expected_reservation_member_count=1
        AND ROW(p_reservation.experiment_id,p_reservation.experiment_version,p_reservation.experiment_config_sha256,
                p_reservation.arm_id,p_reservation.arm_code,p_reservation.portfolio_id,p_reservation.portfolio_version,p_reservation.portfolio_sha256,
                p_reservation.decision_batch_id,p_reservation.decision_batch_version,p_reservation.decision_batch_sha256,
                p_reservation.unit_id,p_reservation.unit_version,p_reservation.unit_sha256,p_reservation.candidate_id,
                p_reservation.security_id,p_reservation.execution_window_id,p_reservation.created_at,p_reservation.created_effect_kind,
                p_reservation.created_effect_ordinal,p_reservation.created_effect_bundle_id,p_reservation.created_effect_bundle_version,
                p_reservation.created_effect_bundle_sha256,p_reservation.effect_key_sha256)
          = ROW(p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
                p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
                p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
                p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
                p_effect.execution_window_id,p_effect.created_at,p_effect.effect_kind,p_effect.effect_ordinal,
                p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,p_effect.effect_key_sha256)
        AND p_observation.subject_kind='RESERVATION' AND p_observation.projection_receipt_version=1
        AND p_observation.projection_receipt_id=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(
            p_effect.effect_key_sha256::text||':RESERVATION:'||p_reservation.reservation_id::text||':1','UTF8'))
        AND ROW(p_observation.experiment_id,p_observation.experiment_version,p_observation.experiment_config_sha256,
                p_observation.arm_id,p_observation.arm_code,p_observation.portfolio_id,p_observation.portfolio_version,
                p_observation.portfolio_sha256,p_observation.economic_operation_key_sha256,p_observation.economic_commit_ordinal,
                p_observation.economic_manifest_root_sha256,p_observation.economic_commit_sha256,p_observation.created_at,p_observation.observed_at)
          = ROW(p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
                p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
                p_effect.effect_key_sha256,p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,
                p_effect.economic_commit_sha256,p_effect.created_at,p_effect.created_at)
        AND ROW(p_observation.reservation_decision_batch_id,p_observation.reservation_decision_batch_version,
                p_observation.reservation_decision_batch_sha256,p_observation.reservation_unit_id,p_observation.reservation_unit_version,
                p_observation.reservation_unit_sha256,p_observation.reservation_candidate_id,p_observation.reservation_security_id,
                p_observation.reservation_execution_window_id,p_observation.reservation_id,p_observation.reservation_effect_key_sha256,
                p_observation.reservation_resource_kind,p_observation.reservation_purpose,p_observation.reservation_cash_account_id,
                p_observation.reservation_cash_currency,p_observation.reservation_resource_identity_sha256,
                p_observation.reservation_creation_sha256,p_observation.observed_row_version,p_observation.observed_projection_sha256)
          = ROW(p_reservation.decision_batch_id,p_reservation.decision_batch_version,p_reservation.decision_batch_sha256,
                p_reservation.unit_id,p_reservation.unit_version,p_reservation.unit_sha256,p_reservation.candidate_id,p_reservation.security_id,
                p_reservation.execution_window_id,p_reservation.reservation_id,p_reservation.effect_key_sha256,
                p_reservation.resource_kind,p_reservation.reservation_purpose,p_reservation.cash_account_id,p_reservation.cash_currency,
                p_reservation.resource_identity_sha256,p_reservation.reservation_creation_sha256,p_reservation.row_version,p_reservation.projection_sha256)
        AND p_observation.reservation_position_lot_id IS NULL AND p_observation.reservation_position_security_id IS NULL
        AND p_observation.reservation_position_lot_creation_sha256 IS NULL
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Q43 和 Q73 的同名字段均取已验证 Q43。其余仅使用原 Q18/Q74 后置来源。
    member_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_admission_reservation_memberships,
        pg_catalog.to_jsonb(p_admission)||pg_catalog.jsonb_build_object(
            'admission_effect_key_sha256',p_admission.effect_key_sha256,'membership_ordinal',0,
            'reservation_purpose',p_reservation.reservation_purpose,'resource_kind',p_reservation.resource_kind,
            'required_amount',p_reservation.initial_amount,'reservation_id',p_reservation.reservation_id,
            'reservation_effect_key_sha256',p_reservation.effect_key_sha256,'reservation_resource_kind',p_reservation.resource_kind,
            'reservation_resource_identity_sha256',p_reservation.resource_identity_sha256,
            'reservation_creation_sha256',p_reservation.reservation_creation_sha256,
            'reservation_projection_receipt_id',p_observation.projection_receipt_id,
            'reservation_projection_receipt_version',p_observation.projection_receipt_version,
            'reservation_observed_row_version',p_observation.observed_row_version,
            'reservation_observed_projection_sha256',p_observation.observed_projection_sha256,
            'reservation_projection_receipt_sha256',p_observation.projection_receipt_sha256,
            'reservation_cash_account_id',p_observation.reservation_cash_account_id,
            'reservation_cash_currency',p_observation.reservation_cash_currency,
            'reservation_position_lot_id',p_observation.reservation_position_lot_id,
            'reservation_position_security_id',p_observation.reservation_position_security_id,
            'reservation_position_lot_creation_sha256',p_observation.reservation_position_lot_creation_sha256));
    member_row.member_sha256:=dayu_shadow_execution._buy_admission_member_hash_v1(member_row);
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes);
    retained_delta:=manifest->'families'->'reservation_deltas'->0->'detail'->'delta';
    IF retained_delta IS NULL OR dayu_platform.encode_pg_retained_json_value_v1(retained_delta,1)
       IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(
           dayu_shadow_execution._buy_admission_reservation_delta_v1(p_effect,p_reservation,member_row),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_RESERVATION_DELTA_INVALID';
    END IF;
    RETURN member_row;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_admission_reservation_delta_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,
    dayu_platform.shadow_admission_reservation_memberships)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,char(64),char(64),numeric)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_actual_buy_admission_effect_v1(dayu_platform.execution_effect_bundles)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,char(64),char(64),numeric)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._seal_buy_admission_member_row_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_reservations,
    dayu_platform.shadow_projection_receipts)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts),
    dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts),
    dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships),
    dayu_shadow_execution._buy_admission_reservation_delta_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,
    dayu_platform.shadow_admission_reservation_memberships),
    dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,char(64),char(64),numeric),
    dayu_shadow_execution._assert_actual_buy_admission_effect_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,char(64),char(64),numeric),
    dayu_shadow_execution._seal_buy_admission_member_row_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_reservations,
    dayu_platform.shadow_projection_receipts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
