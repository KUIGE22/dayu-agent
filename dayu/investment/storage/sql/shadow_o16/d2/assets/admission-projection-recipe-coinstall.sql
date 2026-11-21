CREATE TYPE dayu_fill_control.admission_recipe_rule_v1 AS (
 state_root_mode text,q016_projection_rule text,q017_projection_rule text,
 q018_projection_rule text,q044_projection_rule text,producer_contract_version text,
 release_key text,manifest_sha256 char(64));
CREATE TYPE dayu_fill_control.admission_recipe_roots_v1 AS (
 cash_before_bytes bytea,cash_after_bytes bytea,lot_before_bytes bytea,lot_after_bytes bytea,
 cash_before_root char(64),cash_after_root char(64),lot_before_root char(64),lot_after_root char(64),effect_sha256 char(64));
CREATE TYPE dayu_fill_control.admission_recipe_expansion_v1 AS (
 cash_after dayu_platform.shadow_cash_accounts[],lot_after dayu_platform.shadow_position_lots[],
 cash_after_bytes bytea,lot_after_bytes bytea);
REVOKE ALL ON TYPE dayu_fill_control.admission_recipe_rule_v1,dayu_fill_control.admission_recipe_roots_v1,dayu_fill_control.admission_recipe_expansion_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_fill_control._admission_q016_projection_v1(p_row dayu_platform.shadow_cash_accounts) RETURNS char(64)
LANGUAGE plpgsql STABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_fill_control SET row_security=on SET TimeZone='UTC' AS $q016$
BEGIN
IF p_row.last_effect_bundle_sha256 IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_KNOWN_E_REQUIRED'; END IF;
RETURN dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_CASH_FULL_PROJECTION_V1',dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(p_row.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256)::json),
pg_catalog.json_build_object('name','cash_account_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.cash_account_id::text)::json),
pg_catalog.json_build_object('name','currency','sql_type','char(3)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.currency)::json),
pg_catalog.json_build_object('name','creation_origin','sql_type','varchar(12)','value',dayu_platform.knowledge_text_json_v1(p_row.creation_origin)::json),
pg_catalog.json_build_object('name','created_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','created_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.created_decision_batch_version)::json),
pg_catalog.json_build_object('name','created_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','created_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_unit_id::text)::json),
pg_catalog.json_build_object('name','created_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.created_unit_version)::json),
pg_catalog.json_build_object('name','created_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_unit_sha256)::json),
pg_catalog.json_build_object('name','created_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_candidate_id::text)::json),
pg_catalog.json_build_object('name','created_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_security_id::text)::json),
pg_catalog.json_build_object('name','created_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_execution_window_id::text)::json),
pg_catalog.json_build_object('name','created_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(p_row.created_effect_kind)::json),
pg_catalog.json_build_object('name','created_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(p_row.created_effect_ordinal)::json),
pg_catalog.json_build_object('name','created_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.created_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','created_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.created_effect_bundle_version)::json),
pg_catalog.json_build_object('name','created_effect_bundle_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_effect_bundle_sha256)::json),
pg_catalog.json_build_object('name','last_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','last_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.last_decision_batch_version)::json),
pg_catalog.json_build_object('name','last_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.last_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','last_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_unit_id::text)::json),
pg_catalog.json_build_object('name','last_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.last_unit_version)::json),
pg_catalog.json_build_object('name','last_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.last_unit_sha256)::json),
pg_catalog.json_build_object('name','last_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_candidate_id::text)::json),
pg_catalog.json_build_object('name','last_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_security_id::text)::json),
pg_catalog.json_build_object('name','last_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_execution_window_id::text)::json),
pg_catalog.json_build_object('name','last_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(p_row.last_effect_kind)::json),
pg_catalog.json_build_object('name','last_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(p_row.last_effect_ordinal)::json),
pg_catalog.json_build_object('name','last_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(p_row.last_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','last_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.last_effect_bundle_version)::json),
pg_catalog.json_build_object('name','last_effect_bundle_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(p_row.last_effect_bundle_sha256)::json),
pg_catalog.json_build_object('name','balance_minor','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(p_row.balance_minor)::json),
pg_catalog.json_build_object('name','reserved_minor','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(p_row.reserved_minor)::json),
pg_catalog.json_build_object('name','ledger_cursor','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.ledger_cursor)::json),
pg_catalog.json_build_object('name','row_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(p_row.row_version)::json),
pg_catalog.json_build_object('name','created_at','sql_type','timestamptz','value',dayu_platform.knowledge_timestamp_json_v1(p_row.created_at)::json)
),1));
END;
$q016$;

CREATE FUNCTION dayu_fill_control._admission_recipe_roots_v1(p_rule dayu_fill_control.admission_recipe_rule_v1,
p_effect dayu_platform.execution_effect_bundles,
p_cash_before dayu_platform.shadow_cash_accounts[],
p_cash_after dayu_platform.shadow_cash_accounts[],
p_lot_before dayu_platform.shadow_position_lots[],
p_lot_after dayu_platform.shadow_position_lots[],
p_mutated_cash uuid[],p_mutated_lots uuid[]) RETURNS dayu_fill_control.admission_recipe_roots_v1
LANGUAGE plpgsql STABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_fill_control SET row_security=on SET TimeZone='UTC' AS $roots$
DECLARE
 e dayu_platform.execution_effect_bundles := p_effect;
 r dayu_fill_control.admission_recipe_roots_v1;
 c dayu_platform.shadow_cash_accounts; cb dayu_platform.shadow_cash_accounts;
 l dayu_platform.shadow_position_lots; lb dayu_platform.shadow_position_lots;
 cash_rows dayu_platform.shadow_cash_accounts[]; lot_rows dayu_platform.shadow_position_lots[];
 previous_id uuid; id uuid;
 mutation_index bigint; mutation_count integer;
 i integer; phase_number integer; changed boolean;
 fields json; key_doc json; projection json; entries json[];
 scope_doc json; binding_doc json; fx_doc json; current_ref json; document json; bytes bytea;
 phase_text text; resource_text text; domain_text text;
BEGIN
IF p_rule.state_root_mode IS NULL OR pg_catalog.octet_length(p_rule.state_root_mode) NOT BETWEEN 1 AND 128 OR p_rule.state_root_mode COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.q016_projection_rule IS NULL OR pg_catalog.octet_length(p_rule.q016_projection_rule) NOT BETWEEN 1 AND 128 OR p_rule.q016_projection_rule COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.q017_projection_rule IS NULL OR pg_catalog.octet_length(p_rule.q017_projection_rule) NOT BETWEEN 1 AND 128 OR p_rule.q017_projection_rule COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.q018_projection_rule IS NULL OR pg_catalog.octet_length(p_rule.q018_projection_rule) NOT BETWEEN 1 AND 128 OR p_rule.q018_projection_rule COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.q044_projection_rule IS NULL OR pg_catalog.octet_length(p_rule.q044_projection_rule) NOT BETWEEN 1 AND 128 OR p_rule.q044_projection_rule COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.producer_contract_version IS NULL OR pg_catalog.octet_length(p_rule.producer_contract_version) NOT BETWEEN 1 AND 128 OR p_rule.producer_contract_version COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.release_key IS NULL OR pg_catalog.octet_length(p_rule.release_key) NOT BETWEEN 1 AND 128 OR p_rule.release_key COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.manifest_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_rule.manifest_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_RULE_SHAPE'; END IF;
IF p_rule.state_root_mode COLLATE "C" <> 'ADMISSION_FULL_PROJECTION_RECIPE_V1' OR p_rule.q016_projection_rule COLLATE "C" <> 'Q016_V1' OR p_rule.q017_projection_rule COLLATE "C" <> 'Q017_V1' THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='ADMISSION_RULE_UNSUPPORTED'; END IF;
IF e.tenant_id IS NULL OR
e.experiment_id IS NULL OR
e.experiment_version IS NULL OR
e.experiment_config_sha256 IS NULL OR
(e.experiment_config_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.experiment_config_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.experiment_config_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.experiment_config_sha256),'UTF8')) <> 64) OR
e.decision_batch_id IS NULL OR
e.decision_batch_version IS NULL OR
e.decision_batch_sha256 IS NULL OR
(e.decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.decision_batch_sha256),'UTF8')) <> 64) OR
e.arm_id IS NULL OR
e.arm_code IS NULL OR
(e.arm_code IS NOT NULL AND pg_catalog.char_length(e.arm_code) > 2) OR
e.portfolio_id IS NULL OR
e.portfolio_version IS NULL OR
e.portfolio_sha256 IS NULL OR
(e.portfolio_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.portfolio_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.portfolio_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.portfolio_sha256),'UTF8')) <> 64) OR
e.unit_id IS NULL OR
e.unit_version IS NULL OR
e.unit_sha256 IS NULL OR
(e.unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.unit_sha256),'UTF8')) <> 64) OR
e.candidate_id IS NULL OR
e.security_id IS NULL OR
e.execution_window_id IS NULL OR
e.effect_kind IS NULL OR
(e.effect_kind IS NOT NULL AND pg_catalog.char_length(e.effect_kind) > 24) OR
e.effect_ordinal IS NULL OR
e.execution_effect_bundle_id IS NULL OR
e.effect_bundle_version IS NULL OR
e.proposal_id IS NULL OR
e.proposal_version IS NULL OR
e.proposal_sha256 IS NULL OR
(e.proposal_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.proposal_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.proposal_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.proposal_sha256),'UTF8')) <> 64) OR
e.risk_verdict_id IS NULL OR
e.verdict_sha256 IS NULL OR
(e.verdict_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.verdict_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.verdict_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.verdict_sha256),'UTF8')) <> 64) OR
(e.reverse_of_experiment_config_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_experiment_config_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.reverse_of_experiment_config_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_experiment_config_sha256),'UTF8')) <> 64) OR
(e.reverse_of_decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.reverse_of_decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_decision_batch_sha256),'UTF8')) <> 64) OR
(e.reverse_of_arm_code IS NOT NULL AND pg_catalog.char_length(e.reverse_of_arm_code) > 2) OR
(e.reverse_of_portfolio_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_portfolio_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.reverse_of_portfolio_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_portfolio_sha256),'UTF8')) <> 64) OR
(e.reverse_of_unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.reverse_of_unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_unit_sha256),'UTF8')) <> 64) OR
(e.reverse_of_effect_kind IS NOT NULL AND pg_catalog.char_length(e.reverse_of_effect_kind) > 24) OR
(e.reverse_of_effect_bundle_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_effect_bundle_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.reverse_of_effect_bundle_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.reverse_of_effect_bundle_sha256),'UTF8')) <> 64) OR
e.effect_key_sha256 IS NULL OR
(e.effect_key_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.effect_key_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.effect_key_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.effect_key_sha256),'UTF8')) <> 64) OR
e.economic_commit_ordinal IS NULL OR
e.expected_order_event_count IS NULL OR
e.expected_fill_count IS NULL OR
e.expected_fee_accrual_count IS NULL OR
e.expected_admission_reservation_membership_count IS NULL OR
e.expected_reservation_delta_count IS NULL OR
e.expected_ledger_transaction_count IS NULL OR
e.expected_ledger_posting_count IS NULL OR
e.expected_settlement_obligation_count IS NULL OR
e.expected_checkpoint_count IS NULL OR
e.expected_reversal_manifest_count IS NULL OR
e.expected_cash_created_count IS NULL OR
e.expected_cash_updated_count IS NULL OR
e.expected_lot_created_count IS NULL OR
e.expected_lot_updated_count IS NULL OR
e.expected_child_count IS NULL OR
e.child_manifest_bytes IS NULL OR
e.child_manifest_root_sha256 IS NULL OR
(e.child_manifest_root_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(e.child_manifest_root_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(e.child_manifest_root_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(e.child_manifest_root_sha256),'UTF8')) <> 64) OR
e.created_at IS NULL OR
(e.created_at IS NOT NULL AND NOT pg_catalog.isfinite(e.created_at)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF NOT (e.experiment_config_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.portfolio_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.proposal_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.verdict_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.reverse_of_experiment_config_sha256 IS NULL OR e.reverse_of_experiment_config_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.reverse_of_decision_batch_sha256 IS NULL OR e.reverse_of_decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.reverse_of_portfolio_sha256 IS NULL OR e.reverse_of_portfolio_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.reverse_of_unit_sha256 IS NULL OR e.reverse_of_unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.reverse_of_effect_bundle_sha256 IS NULL OR e.reverse_of_effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.effect_key_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.economic_manifest_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.economic_commit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.cash_projection_before_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.cash_projection_after_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.lot_projection_before_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.lot_projection_after_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.child_manifest_root_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT ((e.effect_kind = 'REVERSAL' AND e.reverse_of_experiment_id IS NOT NULL AND e.reverse_of_experiment_version IS NOT NULL AND e.reverse_of_experiment_config_sha256 IS NOT NULL AND e.reverse_of_decision_batch_id IS NOT NULL AND e.reverse_of_decision_batch_version IS NOT NULL AND e.reverse_of_decision_batch_sha256 IS NOT NULL AND e.reverse_of_arm_id IS NOT NULL AND e.reverse_of_arm_code IS NOT NULL AND e.reverse_of_portfolio_id IS NOT NULL AND e.reverse_of_portfolio_version IS NOT NULL AND e.reverse_of_portfolio_sha256 IS NOT NULL AND e.reverse_of_unit_id IS NOT NULL AND e.reverse_of_unit_version IS NOT NULL AND e.reverse_of_unit_sha256 IS NOT NULL AND e.reverse_of_candidate_id IS NOT NULL AND e.reverse_of_security_id IS NOT NULL AND e.reverse_of_execution_window_id IS NOT NULL AND e.reverse_of_effect_kind IS NOT NULL AND e.reverse_of_effect_ordinal IS NOT NULL AND e.reverse_of_effect_bundle_id IS NOT NULL AND e.reverse_of_effect_bundle_version IS NOT NULL AND e.reverse_of_effect_bundle_sha256 IS NOT NULL AND e.reverse_of_effect_kind <> 'REVERSAL') OR (e.effect_kind <> 'REVERSAL' AND e.reverse_of_experiment_id IS NULL AND e.reverse_of_experiment_version IS NULL AND e.reverse_of_experiment_config_sha256 IS NULL AND e.reverse_of_decision_batch_id IS NULL AND e.reverse_of_decision_batch_version IS NULL AND e.reverse_of_decision_batch_sha256 IS NULL AND e.reverse_of_arm_id IS NULL AND e.reverse_of_arm_code IS NULL AND e.reverse_of_portfolio_id IS NULL AND e.reverse_of_portfolio_version IS NULL AND e.reverse_of_portfolio_sha256 IS NULL AND e.reverse_of_unit_id IS NULL AND e.reverse_of_unit_version IS NULL AND e.reverse_of_unit_sha256 IS NULL AND e.reverse_of_candidate_id IS NULL AND e.reverse_of_security_id IS NULL AND e.reverse_of_execution_window_id IS NULL AND e.reverse_of_effect_kind IS NULL AND e.reverse_of_effect_ordinal IS NULL AND e.reverse_of_effect_bundle_id IS NULL AND e.reverse_of_effect_bundle_version IS NULL AND e.reverse_of_effect_bundle_sha256 IS NULL)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_child_count > 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.effect_ordinal >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.economic_commit_ordinal >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_order_event_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_fill_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_fee_accrual_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_admission_reservation_membership_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_reservation_delta_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_ledger_transaction_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_ledger_posting_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_settlement_obligation_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_checkpoint_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_reversal_manifest_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_cash_created_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_cash_updated_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_lot_created_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.expected_lot_updated_count >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.effect_bundle_version = 1) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (e.effect_kind IN ('ADMISSION','FILL','CANCEL','EXPIRE','SETTLEMENT','REVERSAL')) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF e.reverse_of_experiment_id IS NOT NULL OR e.reverse_of_experiment_version IS NOT NULL OR e.reverse_of_experiment_config_sha256 IS NOT NULL OR e.reverse_of_decision_batch_id IS NOT NULL OR e.reverse_of_decision_batch_version IS NOT NULL OR e.reverse_of_decision_batch_sha256 IS NOT NULL OR e.reverse_of_arm_id IS NOT NULL OR e.reverse_of_arm_code IS NOT NULL OR e.reverse_of_portfolio_id IS NOT NULL OR e.reverse_of_portfolio_version IS NOT NULL OR e.reverse_of_portfolio_sha256 IS NOT NULL OR e.reverse_of_unit_id IS NOT NULL OR e.reverse_of_unit_version IS NOT NULL OR e.reverse_of_unit_sha256 IS NOT NULL OR e.reverse_of_candidate_id IS NOT NULL OR e.reverse_of_security_id IS NOT NULL OR e.reverse_of_execution_window_id IS NOT NULL OR e.reverse_of_effect_kind IS NOT NULL OR e.reverse_of_effect_ordinal IS NOT NULL OR e.reverse_of_effect_bundle_id IS NOT NULL OR e.reverse_of_effect_bundle_version IS NOT NULL OR e.reverse_of_effect_bundle_sha256 IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF e.effect_kind IS DISTINCT FROM 'ADMISSION' OR e.effect_ordinal IS DISTINCT FROM 0 OR e.effect_bundle_version IS DISTINCT FROM 1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF e.cash_projection_before_root_sha256 IS NOT NULL OR e.cash_projection_after_root_sha256 IS NOT NULL OR e.lot_projection_before_root_sha256 IS NOT NULL OR e.lot_projection_after_root_sha256 IS NOT NULL OR e.economic_manifest_root_sha256 IS NOT NULL OR e.economic_commit_sha256 IS NOT NULL OR e.effect_bundle_sha256 IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_DETACHED_EFFECT_REQUIRED'; END IF;
IF p_cash_before IS NULL OR (pg_catalog.cardinality(p_cash_before) > 0 AND (pg_catalog.array_ndims(p_cash_before) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_cash_before,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_cash_after IS NULL OR (pg_catalog.cardinality(p_cash_after) > 0 AND (pg_catalog.array_ndims(p_cash_after) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_cash_after,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_lot_before IS NULL OR (pg_catalog.cardinality(p_lot_before) > 0 AND (pg_catalog.array_ndims(p_lot_before) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_lot_before,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_lot_after IS NULL OR (pg_catalog.cardinality(p_lot_after) > 0 AND (pg_catalog.array_ndims(p_lot_after) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_lot_after,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_mutated_cash IS NULL OR (pg_catalog.cardinality(p_mutated_cash) > 0 AND (pg_catalog.array_ndims(p_mutated_cash) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_mutated_cash,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_mutated_lots IS NULL OR (pg_catalog.cardinality(p_mutated_lots) > 0 AND (pg_catalog.array_ndims(p_mutated_lots) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_mutated_lots,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF pg_catalog.cardinality(p_cash_before) <> pg_catalog.cardinality(p_cash_after) OR pg_catalog.cardinality(p_lot_before) <> pg_catalog.cardinality(p_lot_after) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
previous_id := NULL; FOREACH id IN ARRAY p_mutated_cash LOOP
IF id IS NULL OR (previous_id IS NOT NULL AND pg_catalog.uuid_send(id) <= pg_catalog.uuid_send(previous_id)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
previous_id := id; END LOOP;
previous_id := NULL; FOREACH id IN ARRAY p_mutated_lots LOOP
IF id IS NULL OR (previous_id IS NOT NULL AND pg_catalog.uuid_send(id) <= pg_catalog.uuid_send(previous_id)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
previous_id := id; END LOOP;
scope_doc := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(e.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.portfolio_sha256)::json)
);
fx_doc := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.decision_batch_id::text)::json),
pg_catalog.json_build_object('name','decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.decision_batch_version)::json),
pg_catalog.json_build_object('name','decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.decision_batch_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(e.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.portfolio_sha256)::json),
pg_catalog.json_build_object('name','unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.unit_id::text)::json),
pg_catalog.json_build_object('name','unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.unit_version)::json),
pg_catalog.json_build_object('name','unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(e.unit_sha256)::json),
pg_catalog.json_build_object('name','candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.candidate_id::text)::json),
pg_catalog.json_build_object('name','security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.security_id::text)::json),
pg_catalog.json_build_object('name','execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.execution_window_id::text)::json),
pg_catalog.json_build_object('name','effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(e.effect_kind)::json),
pg_catalog.json_build_object('name','effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(e.effect_ordinal)::json),
pg_catalog.json_build_object('name','execution_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(e.execution_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(e.effect_bundle_version)::json)
);
binding_doc := pg_catalog.json_build_object('state_root_mode',p_rule.state_root_mode,'q016_projection_rule',p_rule.q016_projection_rule,'q017_projection_rule',p_rule.q017_projection_rule,'q018_projection_rule',p_rule.q018_projection_rule,'q044_projection_rule',p_rule.q044_projection_rule,'producer_contract_version',p_rule.producer_contract_version,'release_key',p_rule.release_key,'manifest_sha256',p_rule.manifest_sha256);
resource_text := 'CASH'; domain_text := 'DAYU_ADMISSION_CASH_RECIPE_ROOT_V1';
FOR phase_number IN 1..2 LOOP
phase_text := CASE WHEN phase_number=1 THEN 'BEFORE' ELSE 'AFTER' END;
cash_rows := CASE WHEN phase_number=1 THEN p_cash_before ELSE p_cash_after END;
entries := pg_catalog.array_fill(NULL::json,ARRAY[pg_catalog.cardinality(cash_rows)]); previous_id := NULL;
mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_cash);
FOR i IN 1..pg_catalog.cardinality(cash_rows) LOOP
c := cash_rows[i];
IF c.tenant_id IS NULL OR
c.experiment_id IS NULL OR
c.experiment_version IS NULL OR
c.experiment_config_sha256 IS NULL OR
(c.experiment_config_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.experiment_config_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.experiment_config_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.experiment_config_sha256),'UTF8')) <> 64) OR
c.arm_id IS NULL OR
c.arm_code IS NULL OR
(c.arm_code IS NOT NULL AND pg_catalog.char_length(c.arm_code) > 2) OR
c.portfolio_id IS NULL OR
c.portfolio_version IS NULL OR
c.portfolio_sha256 IS NULL OR
(c.portfolio_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.portfolio_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.portfolio_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.portfolio_sha256),'UTF8')) <> 64) OR
c.cash_account_id IS NULL OR
c.currency IS NULL OR
(c.currency IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.currency),'UTF8')) <> 3) OR
c.creation_origin IS NULL OR
(c.creation_origin IS NOT NULL AND pg_catalog.char_length(c.creation_origin) > 12) OR
(c.created_decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.created_decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_decision_batch_sha256),'UTF8')) <> 64) OR
(c.created_unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.created_unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_unit_sha256),'UTF8')) <> 64) OR
(c.created_effect_kind IS NOT NULL AND pg_catalog.char_length(c.created_effect_kind) > 24) OR
(c.created_effect_bundle_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_effect_bundle_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.created_effect_bundle_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.created_effect_bundle_sha256),'UTF8')) <> 64) OR
(c.last_decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.last_decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_decision_batch_sha256),'UTF8')) <> 64) OR
(c.last_unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.last_unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_unit_sha256),'UTF8')) <> 64) OR
(c.last_effect_kind IS NOT NULL AND pg_catalog.char_length(c.last_effect_kind) > 24) OR
(c.last_effect_bundle_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_effect_bundle_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(c.last_effect_bundle_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(c.last_effect_bundle_sha256),'UTF8')) <> 64) OR
c.balance_minor IS NULL OR
c.reserved_minor IS NULL OR
c.ledger_cursor IS NULL OR
c.row_version IS NULL OR
c.created_at IS NULL OR
(c.created_at IS NOT NULL AND NOT pg_catalog.isfinite(c.created_at)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF NOT (c.balance_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.reserved_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.experiment_config_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.portfolio_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.created_decision_batch_sha256 IS NULL OR c.created_decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.created_unit_sha256 IS NULL OR c.created_unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.created_effect_bundle_sha256 IS NULL OR c.created_effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.last_decision_batch_sha256 IS NULL OR c.last_decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.last_unit_sha256 IS NULL OR c.last_unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.last_effect_bundle_sha256 IS NULL OR c.last_effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.reserved_minor >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.ledger_cursor >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (c.creation_origin IN ('OPENING','EXECUTION')) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
PERFORM dayu_platform.knowledge_numeric_json_v1(c.balance_minor);
PERFORM dayu_platform.knowledge_numeric_json_v1(c.reserved_minor);
IF NOT (c.tenant_id IS NOT DISTINCT FROM e.tenant_id) OR NOT (c.experiment_id IS NOT DISTINCT FROM e.experiment_id) OR NOT (c.experiment_version IS NOT DISTINCT FROM e.experiment_version) OR NOT (pg_catalog.bpcharsend(c.experiment_config_sha256) IS NOT DISTINCT FROM pg_catalog.bpcharsend(e.experiment_config_sha256)) OR NOT (c.arm_id IS NOT DISTINCT FROM e.arm_id) OR NOT (pg_catalog.convert_to(c.arm_code,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(e.arm_code,'UTF8')) OR NOT (c.portfolio_id IS NOT DISTINCT FROM e.portfolio_id) OR NOT (c.portfolio_version IS NOT DISTINCT FROM e.portfolio_version) OR NOT (pg_catalog.bpcharsend(c.portfolio_sha256) IS NOT DISTINCT FROM pg_catalog.bpcharsend(e.portfolio_sha256)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(c.cash_account_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := c.cash_account_id;
changed := false;
IF mutation_index <= mutation_count THEN
 IF p_mutated_cash[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_cash[mutation_index::integer]) < pg_catalog.uuid_send(c.cash_account_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_cash[mutation_index::integer] = c.cash_account_id THEN
  changed := phase_number=2;
  mutation_index := mutation_index+1;
 END IF;
END IF;

IF (NOT changed AND (c.projection_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(c.projection_sha256),'UTF8') !~ '^[0-9a-f]{64}$')) OR (changed AND (c.projection_sha256 IS NOT NULL OR c.last_effect_bundle_sha256 IS NOT NULL)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_PROJECTION_CARRIER'; END IF;
IF phase_number=2 THEN
cb := p_cash_before[i];
IF pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.tenant_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.tenant_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.experiment_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.experiment_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(c.experiment_version),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(cb.experiment_version),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(c.experiment_config_sha256),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(cb.experiment_config_sha256),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.arm_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.arm_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.arm_code),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.arm_code),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.portfolio_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.portfolio_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(c.portfolio_version),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(cb.portfolio_version),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(c.portfolio_sha256),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(cb.portfolio_sha256),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(c.cash_account_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(cb.cash_account_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(c.currency),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(cb.currency),'UTF8') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT changed THEN
IF c IS DISTINCT FROM cb THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_UNDECLARED_CHANGE'; END IF;
ELSE
IF c.row_version IS DISTINCT FROM cb.row_version+1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF c.ledger_cursor IS DISTINCT FROM cb.ledger_cursor+1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_decision_batch_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.decision_batch_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(c.last_decision_batch_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.decision_batch_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_bpchar_json_v1(c.last_decision_batch_sha256) IS DISTINCT FROM dayu_platform.knowledge_bpchar_json_v1(e.decision_batch_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_unit_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.unit_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(c.last_unit_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.unit_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_bpchar_json_v1(c.last_unit_sha256) IS DISTINCT FROM dayu_platform.knowledge_bpchar_json_v1(e.unit_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_candidate_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.candidate_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_security_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.security_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_execution_window_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.execution_window_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_effect_kind) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.effect_kind) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int4_json_v1(c.last_effect_ordinal) IS DISTINCT FROM dayu_platform.knowledge_int4_json_v1(e.effect_ordinal) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(c.last_effect_bundle_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.execution_effect_bundle_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(c.last_effect_bundle_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.effect_bundle_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
END IF;
END IF;
current_ref := pg_catalog.json_build_object('schema','investment.current-effect-hash-ref','version',1,'target_table','Q016','field_path','last_effect_bundle_sha256','fx',fx_doc);
key_doc := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(c.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.portfolio_sha256)::json),
pg_catalog.json_build_object('name','cash_account_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.cash_account_id::text)::json),
pg_catalog.json_build_object('name','currency','sql_type','char(3)','value',dayu_platform.knowledge_bpchar_json_v1(c.currency)::json)
);
IF phase_number=1 THEN
projection := pg_catalog.json_build_object('kind','STORED_NATIVE_SHA256','sha256',dayu_platform.knowledge_bpchar_json_v1(c.projection_sha256)::json);
ELSE
fields := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(c.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.portfolio_sha256)::json),
pg_catalog.json_build_object('name','cash_account_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.cash_account_id::text)::json),
pg_catalog.json_build_object('name','currency','sql_type','char(3)','value',dayu_platform.knowledge_bpchar_json_v1(c.currency)::json),
pg_catalog.json_build_object('name','creation_origin','sql_type','varchar(12)','value',dayu_platform.knowledge_text_json_v1(c.creation_origin)::json),
pg_catalog.json_build_object('name','created_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','created_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.created_decision_batch_version)::json),
pg_catalog.json_build_object('name','created_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.created_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','created_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_unit_id::text)::json),
pg_catalog.json_build_object('name','created_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.created_unit_version)::json),
pg_catalog.json_build_object('name','created_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.created_unit_sha256)::json),
pg_catalog.json_build_object('name','created_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_candidate_id::text)::json),
pg_catalog.json_build_object('name','created_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_security_id::text)::json),
pg_catalog.json_build_object('name','created_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_execution_window_id::text)::json),
pg_catalog.json_build_object('name','created_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(c.created_effect_kind)::json),
pg_catalog.json_build_object('name','created_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(c.created_effect_ordinal)::json),
pg_catalog.json_build_object('name','created_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.created_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','created_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.created_effect_bundle_version)::json),
pg_catalog.json_build_object('name','created_effect_bundle_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.created_effect_bundle_sha256)::json),
pg_catalog.json_build_object('name','last_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','last_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.last_decision_batch_version)::json),
pg_catalog.json_build_object('name','last_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.last_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','last_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_unit_id::text)::json),
pg_catalog.json_build_object('name','last_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.last_unit_version)::json),
pg_catalog.json_build_object('name','last_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(c.last_unit_sha256)::json),
pg_catalog.json_build_object('name','last_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_candidate_id::text)::json),
pg_catalog.json_build_object('name','last_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_security_id::text)::json),
pg_catalog.json_build_object('name','last_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_execution_window_id::text)::json),
pg_catalog.json_build_object('name','last_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(c.last_effect_kind)::json),
pg_catalog.json_build_object('name','last_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(c.last_effect_ordinal)::json),
pg_catalog.json_build_object('name','last_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(c.last_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','last_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.last_effect_bundle_version)::json),
pg_catalog.json_build_object('name','last_effect_bundle_sha256','sql_type','char(64)','value',CASE WHEN changed THEN current_ref ELSE dayu_platform.knowledge_bpchar_json_v1(c.last_effect_bundle_sha256)::json END),
pg_catalog.json_build_object('name','balance_minor','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(c.balance_minor)::json),
pg_catalog.json_build_object('name','reserved_minor','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(c.reserved_minor)::json),
pg_catalog.json_build_object('name','ledger_cursor','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.ledger_cursor)::json),
pg_catalog.json_build_object('name','row_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(c.row_version)::json),
pg_catalog.json_build_object('name','created_at','sql_type','timestamptz','value',dayu_platform.knowledge_timestamp_json_v1(c.created_at)::json)
);
projection := pg_catalog.json_build_object('kind','FULL_NATIVE_RECIPE','algorithm',p_rule.q016_projection_rule,'fields',fields);
END IF;
entries[i] := pg_catalog.json_build_object('key',key_doc,'projection',projection);
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

document := pg_catalog.json_build_object('schema','investment.admission.projection-recipe-root','version',1,'rule_binding',binding_doc,'phase',phase_text,'resource_kind',resource_text,'scope',scope_doc,'entries',pg_catalog.array_to_json(entries));
bytes := dayu_platform.encode_pg_retained_json_value_v1(document,1);
IF phase_text='BEFORE' THEN r.cash_before_bytes := bytes; r.cash_before_root := dayu_platform._economic_hash_v1_internal(domain_text,bytes); END IF;
IF phase_text='AFTER' THEN r.cash_after_bytes := bytes; r.cash_after_root := dayu_platform._economic_hash_v1_internal(domain_text,bytes); END IF;
END LOOP;
resource_text := 'LOT'; domain_text := 'DAYU_ADMISSION_LOT_RECIPE_ROOT_V1';
FOR phase_number IN 1..2 LOOP
phase_text := CASE WHEN phase_number=1 THEN 'BEFORE' ELSE 'AFTER' END;
lot_rows := CASE WHEN phase_number=1 THEN p_lot_before ELSE p_lot_after END;
entries := pg_catalog.array_fill(NULL::json,ARRAY[pg_catalog.cardinality(lot_rows)]); previous_id := NULL;
mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_lots);
FOR i IN 1..pg_catalog.cardinality(lot_rows) LOOP
l := lot_rows[i];
IF l.tenant_id IS NULL OR
l.experiment_id IS NULL OR
l.experiment_version IS NULL OR
l.experiment_config_sha256 IS NULL OR
(l.experiment_config_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.experiment_config_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.experiment_config_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.experiment_config_sha256),'UTF8')) <> 64) OR
l.arm_id IS NULL OR
l.arm_code IS NULL OR
(l.arm_code IS NOT NULL AND pg_catalog.char_length(l.arm_code) > 2) OR
l.portfolio_id IS NULL OR
l.portfolio_version IS NULL OR
l.portfolio_sha256 IS NULL OR
(l.portfolio_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.portfolio_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.portfolio_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.portfolio_sha256),'UTF8')) <> 64) OR
l.lot_id IS NULL OR
l.security_id IS NULL OR
l.acquired_market_date IS NULL OR
(l.acquired_market_date IS NOT NULL AND NOT pg_catalog.isfinite(l.acquired_market_date)) OR
l.creation_origin IS NULL OR
(l.creation_origin IS NOT NULL AND pg_catalog.char_length(l.creation_origin) > 12) OR
(l.created_decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.created_decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_decision_batch_sha256),'UTF8')) <> 64) OR
(l.created_unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.created_unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_unit_sha256),'UTF8')) <> 64) OR
(l.created_effect_kind IS NOT NULL AND pg_catalog.char_length(l.created_effect_kind) > 24) OR
(l.created_effect_bundle_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_effect_bundle_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.created_effect_bundle_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.created_effect_bundle_sha256),'UTF8')) <> 64) OR
(l.last_decision_batch_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_decision_batch_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.last_decision_batch_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_decision_batch_sha256),'UTF8')) <> 64) OR
(l.last_unit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_unit_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.last_unit_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_unit_sha256),'UTF8')) <> 64) OR
(l.last_effect_kind IS NOT NULL AND pg_catalog.char_length(l.last_effect_kind) > 24) OR
(l.last_effect_bundle_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_effect_bundle_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.last_effect_bundle_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.last_effect_bundle_sha256),'UTF8')) <> 64) OR
(l.creating_order_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.creating_order_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.creating_order_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.creating_order_sha256),'UTF8')) <> 64) OR
(l.creating_fill_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.creating_fill_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.creating_fill_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.creating_fill_sha256),'UTF8')) <> 64) OR
l.quantity IS NULL OR
l.settled_quantity IS NULL OR
l.reserved_quantity IS NULL OR
l.unit_cost_minor IS NULL OR
l.currency IS NULL OR
(l.currency IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.currency),'UTF8')) <> 3) OR
l.lot_creation_sha256 IS NULL OR
(l.lot_creation_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(l.lot_creation_sha256),'UTF8') !~ '^[0-9a-f]{64}$') OR
(l.lot_creation_sha256 IS NOT NULL AND pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(l.lot_creation_sha256),'UTF8')) <> 64) OR
l.row_version IS NULL OR
l.created_at IS NULL OR
(l.created_at IS NOT NULL AND NOT pg_catalog.isfinite(l.created_at)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF NOT (l.quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.settled_quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.reserved_quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.unit_cost_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.experiment_config_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.portfolio_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.created_decision_batch_sha256 IS NULL OR l.created_decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.created_unit_sha256 IS NULL OR l.created_unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.created_effect_bundle_sha256 IS NULL OR l.created_effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.last_decision_batch_sha256 IS NULL OR l.last_decision_batch_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.last_unit_sha256 IS NULL OR l.last_unit_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.last_effect_bundle_sha256 IS NULL OR l.last_effect_bundle_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.creating_order_sha256 IS NULL OR l.creating_order_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.creating_fill_sha256 IS NULL OR l.creating_fill_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.lot_creation_sha256 ~ '^[0-9a-f]{64}$') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.quantity > 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.unit_cost_minor >= 0) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.creation_origin IN ('OPENING','EXECUTION')) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.settled_quantity BETWEEN 0 AND l.quantity) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT (l.reserved_quantity BETWEEN 0 AND l.settled_quantity) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
PERFORM dayu_platform.knowledge_numeric_json_v1(l.quantity);
PERFORM dayu_platform.knowledge_numeric_json_v1(l.settled_quantity);
PERFORM dayu_platform.knowledge_numeric_json_v1(l.reserved_quantity);
PERFORM dayu_platform.knowledge_numeric_json_v1(l.unit_cost_minor);
IF NOT (l.tenant_id IS NOT DISTINCT FROM e.tenant_id) OR NOT (l.experiment_id IS NOT DISTINCT FROM e.experiment_id) OR NOT (l.experiment_version IS NOT DISTINCT FROM e.experiment_version) OR NOT (pg_catalog.bpcharsend(l.experiment_config_sha256) IS NOT DISTINCT FROM pg_catalog.bpcharsend(e.experiment_config_sha256)) OR NOT (l.arm_id IS NOT DISTINCT FROM e.arm_id) OR NOT (pg_catalog.convert_to(l.arm_code,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(e.arm_code,'UTF8')) OR NOT (l.portfolio_id IS NOT DISTINCT FROM e.portfolio_id) OR NOT (l.portfolio_version IS NOT DISTINCT FROM e.portfolio_version) OR NOT (pg_catalog.bpcharsend(l.portfolio_sha256) IS NOT DISTINCT FROM pg_catalog.bpcharsend(e.portfolio_sha256)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(l.lot_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := l.lot_id;
changed := false;
IF mutation_index <= mutation_count THEN
 IF p_mutated_lots[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_lots[mutation_index::integer]) < pg_catalog.uuid_send(l.lot_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_lots[mutation_index::integer] = l.lot_id THEN
  changed := phase_number=2;
  mutation_index := mutation_index+1;
 END IF;
END IF;

IF (NOT changed AND (l.projection_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(l.projection_sha256),'UTF8') !~ '^[0-9a-f]{64}$')) OR (changed AND (l.projection_sha256 IS NOT NULL OR l.last_effect_bundle_sha256 IS NOT NULL)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_PROJECTION_CARRIER'; END IF;
IF phase_number=2 THEN
lb := p_lot_before[i];
IF pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.tenant_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.tenant_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.experiment_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.experiment_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(l.experiment_version),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(lb.experiment_version),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(l.experiment_config_sha256),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(lb.experiment_config_sha256),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.arm_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.arm_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.arm_code),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.arm_code),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.portfolio_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.portfolio_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(l.portfolio_version),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_int8_json_v1(lb.portfolio_version),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(l.portfolio_sha256),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_bpchar_json_v1(lb.portfolio_sha256),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.lot_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.lot_id::text),'UTF8') OR pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(l.security_id::text),'UTF8') IS DISTINCT FROM pg_catalog.convert_to(dayu_platform.knowledge_text_json_v1(lb.security_id::text),'UTF8') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF NOT changed THEN
IF l IS DISTINCT FROM lb THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_UNDECLARED_CHANGE'; END IF;
ELSE
IF l.row_version IS DISTINCT FROM lb.row_version+1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_decision_batch_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.decision_batch_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(l.last_decision_batch_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.decision_batch_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_bpchar_json_v1(l.last_decision_batch_sha256) IS DISTINCT FROM dayu_platform.knowledge_bpchar_json_v1(e.decision_batch_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_unit_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.unit_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(l.last_unit_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.unit_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_bpchar_json_v1(l.last_unit_sha256) IS DISTINCT FROM dayu_platform.knowledge_bpchar_json_v1(e.unit_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_candidate_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.candidate_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_security_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.security_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_execution_window_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.execution_window_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_effect_kind) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.effect_kind) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int4_json_v1(l.last_effect_ordinal) IS DISTINCT FROM dayu_platform.knowledge_int4_json_v1(e.effect_ordinal) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_text_json_v1(l.last_effect_bundle_id::text) IS DISTINCT FROM dayu_platform.knowledge_text_json_v1(e.execution_effect_bundle_id::text) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
IF dayu_platform.knowledge_int8_json_v1(l.last_effect_bundle_version) IS DISTINCT FROM dayu_platform.knowledge_int8_json_v1(e.effect_bundle_version) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_CURRENT_FX'; END IF;
END IF;
END IF;
current_ref := pg_catalog.json_build_object('schema','investment.current-effect-hash-ref','version',1,'target_table','Q017','field_path','last_effect_bundle_sha256','fx',fx_doc);
key_doc := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(l.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.portfolio_sha256)::json),
pg_catalog.json_build_object('name','lot_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.lot_id::text)::json),
pg_catalog.json_build_object('name','security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.security_id::text)::json)
);
IF phase_number=1 THEN
projection := pg_catalog.json_build_object('kind','STORED_NATIVE_SHA256','sha256',dayu_platform.knowledge_bpchar_json_v1(l.projection_sha256)::json);
ELSE
fields := pg_catalog.json_build_array(
pg_catalog.json_build_object('name','tenant_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.tenant_id::text)::json),
pg_catalog.json_build_object('name','experiment_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.experiment_id::text)::json),
pg_catalog.json_build_object('name','experiment_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.experiment_version)::json),
pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.experiment_config_sha256)::json),
pg_catalog.json_build_object('name','arm_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.arm_id::text)::json),
pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)','value',dayu_platform.knowledge_text_json_v1(l.arm_code)::json),
pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.portfolio_id::text)::json),
pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.portfolio_version)::json),
pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.portfolio_sha256)::json),
pg_catalog.json_build_object('name','lot_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.lot_id::text)::json),
pg_catalog.json_build_object('name','security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.security_id::text)::json),
pg_catalog.json_build_object('name','acquired_market_date','sql_type','date','value',dayu_platform.c9_native_date_json_v1(l.acquired_market_date)::json),
pg_catalog.json_build_object('name','creation_origin','sql_type','varchar(12)','value',dayu_platform.knowledge_text_json_v1(l.creation_origin)::json),
pg_catalog.json_build_object('name','created_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','created_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.created_decision_batch_version)::json),
pg_catalog.json_build_object('name','created_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.created_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','created_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_unit_id::text)::json),
pg_catalog.json_build_object('name','created_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.created_unit_version)::json),
pg_catalog.json_build_object('name','created_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.created_unit_sha256)::json),
pg_catalog.json_build_object('name','created_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_candidate_id::text)::json),
pg_catalog.json_build_object('name','created_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_security_id::text)::json),
pg_catalog.json_build_object('name','created_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_execution_window_id::text)::json),
pg_catalog.json_build_object('name','created_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(l.created_effect_kind)::json),
pg_catalog.json_build_object('name','created_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(l.created_effect_ordinal)::json),
pg_catalog.json_build_object('name','created_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.created_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','created_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.created_effect_bundle_version)::json),
pg_catalog.json_build_object('name','created_effect_bundle_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.created_effect_bundle_sha256)::json),
pg_catalog.json_build_object('name','last_decision_batch_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_decision_batch_id::text)::json),
pg_catalog.json_build_object('name','last_decision_batch_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.last_decision_batch_version)::json),
pg_catalog.json_build_object('name','last_decision_batch_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.last_decision_batch_sha256)::json),
pg_catalog.json_build_object('name','last_unit_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_unit_id::text)::json),
pg_catalog.json_build_object('name','last_unit_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.last_unit_version)::json),
pg_catalog.json_build_object('name','last_unit_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.last_unit_sha256)::json),
pg_catalog.json_build_object('name','last_candidate_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_candidate_id::text)::json),
pg_catalog.json_build_object('name','last_security_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_security_id::text)::json),
pg_catalog.json_build_object('name','last_execution_window_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_execution_window_id::text)::json),
pg_catalog.json_build_object('name','last_effect_kind','sql_type','varchar(24)','value',dayu_platform.knowledge_text_json_v1(l.last_effect_kind)::json),
pg_catalog.json_build_object('name','last_effect_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(l.last_effect_ordinal)::json),
pg_catalog.json_build_object('name','last_effect_bundle_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.last_effect_bundle_id::text)::json),
pg_catalog.json_build_object('name','last_effect_bundle_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.last_effect_bundle_version)::json),
pg_catalog.json_build_object('name','last_effect_bundle_sha256','sql_type','char(64)','value',CASE WHEN changed THEN current_ref ELSE dayu_platform.knowledge_bpchar_json_v1(l.last_effect_bundle_sha256)::json END),
pg_catalog.json_build_object('name','creating_order_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.creating_order_id::text)::json),
pg_catalog.json_build_object('name','creating_order_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.creating_order_version)::json),
pg_catalog.json_build_object('name','creating_order_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.creating_order_sha256)::json),
pg_catalog.json_build_object('name','creating_fill_id','sql_type','uuid','value',dayu_platform.knowledge_text_json_v1(l.creating_fill_id::text)::json),
pg_catalog.json_build_object('name','creating_fill_ordinal','sql_type','integer','value',dayu_platform.knowledge_int4_json_v1(l.creating_fill_ordinal)::json),
pg_catalog.json_build_object('name','creating_fill_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.creating_fill_sha256)::json),
pg_catalog.json_build_object('name','quantity','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(l.quantity)::json),
pg_catalog.json_build_object('name','settled_quantity','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(l.settled_quantity)::json),
pg_catalog.json_build_object('name','reserved_quantity','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(l.reserved_quantity)::json),
pg_catalog.json_build_object('name','unit_cost_minor','sql_type','numeric(38,0)','value',dayu_platform.knowledge_numeric_json_v1(l.unit_cost_minor)::json),
pg_catalog.json_build_object('name','currency','sql_type','char(3)','value',dayu_platform.knowledge_bpchar_json_v1(l.currency)::json),
pg_catalog.json_build_object('name','lot_creation_sha256','sql_type','char(64)','value',dayu_platform.knowledge_bpchar_json_v1(l.lot_creation_sha256)::json),
pg_catalog.json_build_object('name','row_version','sql_type','bigint','value',dayu_platform.knowledge_int8_json_v1(l.row_version)::json),
pg_catalog.json_build_object('name','created_at','sql_type','timestamptz','value',dayu_platform.knowledge_timestamp_json_v1(l.created_at)::json)
);
projection := pg_catalog.json_build_object('kind','FULL_NATIVE_RECIPE','algorithm',p_rule.q017_projection_rule,'fields',fields);
END IF;
entries[i] := pg_catalog.json_build_object('key',key_doc,'projection',projection);
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

document := pg_catalog.json_build_object('schema','investment.admission.projection-recipe-root','version',1,'rule_binding',binding_doc,'phase',phase_text,'resource_kind',resource_text,'scope',scope_doc,'entries',pg_catalog.array_to_json(entries));
bytes := dayu_platform.encode_pg_retained_json_value_v1(document,1);
IF phase_text='BEFORE' THEN r.lot_before_bytes := bytes; r.lot_before_root := dayu_platform._economic_hash_v1_internal(domain_text,bytes); END IF;
IF phase_text='AFTER' THEN r.lot_after_bytes := bytes; r.lot_after_root := dayu_platform._economic_hash_v1_internal(domain_text,bytes); END IF;
END LOOP;
e.cash_projection_before_root_sha256 := r.cash_before_root;
e.cash_projection_after_root_sha256 := r.cash_after_root;
e.lot_projection_before_root_sha256 := r.lot_before_root;
e.lot_projection_after_root_sha256 := r.lot_after_root;
r.effect_sha256 := dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(e),'UTF8'));
RETURN r;
END;
$roots$;

CREATE FUNCTION dayu_fill_control._admission_recipe_assert_actual_v1(p_rule dayu_fill_control.admission_recipe_rule_v1,
p_effect dayu_platform.execution_effect_bundles,
p_cash_before dayu_platform.shadow_cash_accounts[],
p_cash_actual dayu_platform.shadow_cash_accounts[],
p_lot_before dayu_platform.shadow_position_lots[],
p_lot_actual dayu_platform.shadow_position_lots[],
p_mutated_cash uuid[],p_mutated_lots uuid[],p_expected dayu_fill_control.admission_recipe_roots_v1) RETURNS void
LANGUAGE plpgsql STABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_fill_control SET row_security=on SET TimeZone='UTC' AS $actual$
DECLARE
 e dayu_platform.execution_effect_bundles := p_effect;
 r dayu_fill_control.admission_recipe_roots_v1;
 ca dayu_platform.shadow_cash_accounts[] := p_cash_actual;
 la dayu_platform.shadow_position_lots[] := p_lot_actual;
 c dayu_platform.shadow_cash_accounts; l dayu_platform.shadow_position_lots;
 i integer; mutation_index bigint; mutation_count integer; previous_id uuid; changed boolean;
BEGIN
IF p_expected.cash_before_bytes IS NULL OR pg_catalog.octet_length(p_expected.cash_before_bytes) NOT BETWEEN 1 AND 402653184 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF p_expected.cash_before_root IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_expected.cash_before_root),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.convert_from(p_expected.cash_before_bytes,'UTF8')::json,1) IS DISTINCT FROM p_expected.cash_before_bytes OR pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_CASH_RECIPE_ROOT_V1',p_expected.cash_before_bytes)) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_expected.cash_after_bytes IS NULL OR pg_catalog.octet_length(p_expected.cash_after_bytes) NOT BETWEEN 1 AND 402653184 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF p_expected.cash_after_root IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_expected.cash_after_root),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.convert_from(p_expected.cash_after_bytes,'UTF8')::json,1) IS DISTINCT FROM p_expected.cash_after_bytes OR pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_CASH_RECIPE_ROOT_V1',p_expected.cash_after_bytes)) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_expected.lot_before_bytes IS NULL OR pg_catalog.octet_length(p_expected.lot_before_bytes) NOT BETWEEN 1 AND 402653184 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF p_expected.lot_before_root IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_expected.lot_before_root),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.convert_from(p_expected.lot_before_bytes,'UTF8')::json,1) IS DISTINCT FROM p_expected.lot_before_bytes OR pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_LOT_RECIPE_ROOT_V1',p_expected.lot_before_bytes)) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_expected.lot_after_bytes IS NULL OR pg_catalog.octet_length(p_expected.lot_after_bytes) NOT BETWEEN 1 AND 402653184 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF p_expected.lot_after_root IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_expected.lot_after_root),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.convert_from(p_expected.lot_after_bytes,'UTF8')::json,1) IS DISTINCT FROM p_expected.lot_after_bytes OR pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_LOT_RECIPE_ROOT_V1',p_expected.lot_after_bytes)) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_expected.effect_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_expected.effect_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_EXPECTED_NINE'; END IF;
IF p_effect.effect_bundle_sha256 IS NULL OR pg_catalog.bpcharsend(p_effect.effect_bundle_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.effect_sha256) OR pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.effect_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_effect.economic_manifest_root_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_effect.economic_manifest_root_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ACTUAL_EFFECT_SHAPE'; END IF;
IF p_effect.economic_commit_sha256 IS NULL OR pg_catalog.convert_from(pg_catalog.bpcharsend(p_effect.economic_commit_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ACTUAL_EFFECT_SHAPE'; END IF;
IF pg_catalog.bpcharsend(p_effect.cash_projection_before_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.cash_projection_after_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.lot_projection_before_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.lot_projection_after_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF p_cash_actual IS NULL OR (pg_catalog.cardinality(p_cash_actual) > 0 AND (pg_catalog.array_ndims(p_cash_actual) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_cash_actual,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_lot_actual IS NULL OR (pg_catalog.cardinality(p_lot_actual) > 0 AND (pg_catalog.array_ndims(p_lot_actual) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_lot_actual,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_mutated_cash IS NULL OR (pg_catalog.cardinality(p_mutated_cash) > 0 AND (pg_catalog.array_ndims(p_mutated_cash) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_mutated_cash,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
IF p_mutated_lots IS NULL OR (pg_catalog.cardinality(p_mutated_lots) > 0 AND (pg_catalog.array_ndims(p_mutated_lots) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_mutated_lots,1) IS DISTINCT FROM 1)) THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_ARRAY_SHAPE'; END IF;
mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_cash); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(ca) LOOP
c := ca[i];
changed := false;
IF c.cash_account_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(c.cash_account_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := c.cash_account_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_cash[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_cash[mutation_index::integer]) < pg_catalog.uuid_send(c.cash_account_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_cash[mutation_index::integer] = c.cash_account_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
IF changed THEN
IF pg_catalog.bpcharsend(c.last_effect_bundle_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_effect.effect_bundle_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(c.projection_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(dayu_fill_control._admission_q016_projection_v1(c)) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
c.last_effect_bundle_sha256 := NULL; c.projection_sha256 := NULL; ca[i] := c;
END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_lots); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(la) LOOP
l := la[i];
changed := false;
IF l.lot_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(l.lot_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := l.lot_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_lots[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_lots[mutation_index::integer]) < pg_catalog.uuid_send(l.lot_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_lots[mutation_index::integer] = l.lot_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
IF changed THEN
IF pg_catalog.bpcharsend(l.last_effect_bundle_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_effect.effect_bundle_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(l.projection_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',pg_catalog.convert_to(dayu_platform._economic_q017_hash_json_v1_internal(l),'UTF8'))) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
l.last_effect_bundle_sha256 := NULL; l.projection_sha256 := NULL; la[i] := l;
END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

e.cash_projection_before_root_sha256 := NULL;
e.cash_projection_after_root_sha256 := NULL;
e.lot_projection_before_root_sha256 := NULL;
e.lot_projection_after_root_sha256 := NULL;
e.economic_manifest_root_sha256 := NULL;
e.economic_commit_sha256 := NULL;
e.effect_bundle_sha256 := NULL;
r := dayu_fill_control._admission_recipe_roots_v1(p_rule,e,p_cash_before,ca,p_lot_before,la,p_mutated_cash,p_mutated_lots);
IF r.cash_before_bytes IS DISTINCT FROM p_expected.cash_before_bytes OR pg_catalog.bpcharsend(r.cash_before_root) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF r.cash_after_bytes IS DISTINCT FROM p_expected.cash_after_bytes OR pg_catalog.bpcharsend(r.cash_after_root) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.cash_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF r.lot_before_bytes IS DISTINCT FROM p_expected.lot_before_bytes OR pg_catalog.bpcharsend(r.lot_before_root) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF r.lot_after_bytes IS DISTINCT FROM p_expected.lot_after_bytes OR pg_catalog.bpcharsend(r.lot_after_root) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.lot_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(r.effect_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(p_expected.effect_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
RETURN;
END;
$actual$;

CREATE FUNCTION dayu_fill_control._admission_recipe_expand_v1(p_rule dayu_fill_control.admission_recipe_rule_v1,
p_effect dayu_platform.execution_effect_bundles,
p_cash_before dayu_platform.shadow_cash_accounts[],
p_cash_after dayu_platform.shadow_cash_accounts[],
p_lot_before dayu_platform.shadow_position_lots[],
p_lot_after dayu_platform.shadow_position_lots[],
p_mutated_cash uuid[],p_mutated_lots uuid[]) RETURNS dayu_fill_control.admission_recipe_expansion_v1
LANGUAGE plpgsql STABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_fill_control SET row_security=on SET TimeZone='UTC' AS $expand$
DECLARE
 e dayu_platform.execution_effect_bundles := p_effect;
 r dayu_fill_control.admission_recipe_roots_v1;
 inverse dayu_fill_control.admission_recipe_roots_v1;
 result dayu_fill_control.admission_recipe_expansion_v1;
 c dayu_platform.shadow_cash_accounts; l dayu_platform.shadow_position_lots;
 ca dayu_platform.shadow_cash_accounts[] := p_cash_after;
 la dayu_platform.shadow_position_lots[] := p_lot_after;
 i integer; mutation_index bigint; mutation_count integer; previous_id uuid; changed boolean;
BEGIN
e.cash_projection_before_root_sha256 := NULL;
e.cash_projection_after_root_sha256 := NULL;
e.lot_projection_before_root_sha256 := NULL;
e.lot_projection_after_root_sha256 := NULL;
e.economic_manifest_root_sha256 := NULL;
e.economic_commit_sha256 := NULL;
e.effect_bundle_sha256 := NULL;
IF p_effect.economic_manifest_root_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(p_effect.economic_manifest_root_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_FUTURE_SHA_SHAPE'; END IF;
IF p_effect.economic_commit_sha256 IS NOT NULL AND pg_catalog.convert_from(pg_catalog.bpcharsend(p_effect.economic_commit_sha256),'UTF8') !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_FUTURE_SHA_SHAPE'; END IF;
r := dayu_fill_control._admission_recipe_roots_v1(p_rule,e,p_cash_before,p_cash_after,p_lot_before,p_lot_after,p_mutated_cash,p_mutated_lots);
IF pg_catalog.bpcharsend(p_effect.cash_projection_before_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(r.cash_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.cash_projection_after_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(r.cash_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.lot_projection_before_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(r.lot_before_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.lot_projection_after_root_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(r.lot_after_root) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
IF pg_catalog.bpcharsend(p_effect.effect_bundle_sha256) IS DISTINCT FROM pg_catalog.bpcharsend(r.effect_sha256) OR dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8')) IS DISTINCT FROM r.effect_sha256 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_RECIPE_CONSTRAINT'; END IF;
mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_cash); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(ca) LOOP
c := ca[i];
changed := false;
IF c.cash_account_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(c.cash_account_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := c.cash_account_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_cash[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_cash[mutation_index::integer]) < pg_catalog.uuid_send(c.cash_account_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_cash[mutation_index::integer] = c.cash_account_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
IF changed THEN
c.last_effect_bundle_sha256 := r.effect_sha256;
c.projection_sha256 := dayu_fill_control._admission_q016_projection_v1(c);
ca[i] := c;
END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_lots); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(la) LOOP
l := la[i];
changed := false;
IF l.lot_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(l.lot_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := l.lot_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_lots[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_lots[mutation_index::integer]) < pg_catalog.uuid_send(l.lot_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_lots[mutation_index::integer] = l.lot_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
IF changed THEN
l.last_effect_bundle_sha256 := r.effect_sha256;
l.projection_sha256 := dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',pg_catalog.convert_to(dayu_platform._economic_q017_hash_json_v1_internal(l),'UTF8'));
la[i] := l;
END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

-- 以实际 literal 展开值逆归一，不重算未变行。
result.cash_after := ca; result.lot_after := la;
mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_cash); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(ca) LOOP
 c := ca[i];
changed := false;
IF c.cash_account_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(c.cash_account_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := c.cash_account_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_cash[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_cash[mutation_index::integer]) < pg_catalog.uuid_send(c.cash_account_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_cash[mutation_index::integer] = c.cash_account_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
 IF changed THEN
 c.last_effect_bundle_sha256 := NULL; c.projection_sha256 := NULL; ca[i] := c; END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

mutation_index := 1; mutation_count := pg_catalog.cardinality(p_mutated_lots); previous_id := NULL;
FOR i IN 1..pg_catalog.cardinality(la) LOOP
 l := la[i];
changed := false;
IF l.lot_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ADMISSION_NATIVE_SHAPE'; END IF;
IF previous_id IS NOT NULL AND pg_catalog.uuid_send(l.lot_id) <= pg_catalog.uuid_send(previous_id) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_NATIVE_PK_OR_ORDER'; END IF;
previous_id := l.lot_id;
IF mutation_index <= mutation_count THEN
 IF p_mutated_lots[mutation_index::integer] IS NULL OR pg_catalog.uuid_send(p_mutated_lots[mutation_index::integer]) < pg_catalog.uuid_send(l.lot_id) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE';
 END IF;
 IF p_mutated_lots[mutation_index::integer] = l.lot_id THEN
  changed := true;
  mutation_index := mutation_index+1;
 END IF;
END IF;
 IF changed THEN
 l.last_effect_bundle_sha256 := NULL; l.projection_sha256 := NULL; la[i] := l; END IF;
END LOOP;
IF mutation_index <= mutation_count THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_MUTATED_EXACT_ONE'; END IF;

inverse := dayu_fill_control._admission_recipe_roots_v1(p_rule,e,p_cash_before,ca,p_lot_before,la,p_mutated_cash,p_mutated_lots);
IF inverse IS DISTINCT FROM r THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ADMISSION_EXPANSION_INVERSE'; END IF;
result.cash_after_bytes := r.cash_after_bytes; result.lot_after_bytes := r.lot_after_bytes;
RETURN result;
END;
$expand$;

REVOKE ALL ON FUNCTION dayu_fill_control._admission_q016_projection_v1(dayu_platform.shadow_cash_accounts) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

REVOKE ALL ON FUNCTION dayu_fill_control._admission_recipe_roots_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[]) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

REVOKE ALL ON FUNCTION dayu_fill_control._admission_recipe_assert_actual_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[],dayu_fill_control.admission_recipe_roots_v1) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

REVOKE ALL ON FUNCTION dayu_fill_control._admission_recipe_expand_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[]) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER TYPE dayu_fill_control.admission_recipe_rule_v1 OWNER TO dayu_platform_function_owner;
ALTER TYPE dayu_fill_control.admission_recipe_roots_v1 OWNER TO dayu_platform_function_owner;
ALTER TYPE dayu_fill_control.admission_recipe_expansion_v1 OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._admission_q016_projection_v1(dayu_platform.shadow_cash_accounts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._admission_recipe_roots_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[]) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._admission_recipe_assert_actual_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[],dayu_fill_control.admission_recipe_roots_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._admission_recipe_expand_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_position_lots[],uuid[],uuid[]) OWNER TO dayu_platform_function_owner;
