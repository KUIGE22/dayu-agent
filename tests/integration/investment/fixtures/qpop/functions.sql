CREATE FUNCTION dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant_id uuid, p_experiment_id uuid, p_experiment_version bigint)
RETURNS text
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $population_v1$
DECLARE
  v_experiment record;
  v_member record;
  v_members pg_catalog.text := '';
  v_experiment_fields pg_catalog.text;
  v_member_fields pg_catalog.text;
  v_body pg_catalog.text;
  v_count pg_catalog.int8 := 0;
BEGIN
  -- 仅固定实验 PK 输入；无 relation/field/domain/body/expected-row 选择器。
  SELECT e.tenant_id, e.experiment_id, e.experiment_version, e.experiment_config_sha256
    INTO v_experiment
    FROM dayu_platform.quant_experiments AS e
    WHERE e.tenant_id = p_tenant_id
      AND e.experiment_id = p_experiment_id
      AND e.experiment_version = p_experiment_version;
  IF NOT FOUND THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  IF v_experiment.tenant_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid
     OR v_experiment.experiment_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  v_experiment_fields := '[' ||
      '{"column_name":"tenant_id","value":' ||
      ('{"kind":"UUID","value":"' || v_experiment."tenant_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"experiment_id","value":' ||
      ('{"kind":"UUID","value":"' || v_experiment."experiment_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"experiment_version","value":' ||
      ('{"kind":"I64","value":' || v_experiment."experiment_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"experiment_config_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_experiment."experiment_config_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ']';
  FOR v_member IN
    SELECT u."tenant_id", u."experiment_id", u."experiment_version", u."experiment_config_sha256", u."decision_batch_id", u."decision_batch_version", u."decision_batch_sha256", u."unit_id", u."unit_version", u."unit_sha256", u."candidate_id", u."security_id", u."input_snapshot_id", u."input_snapshot_version", u."input_snapshot_sha256", u."valuation_snapshot_id", u."valuation_snapshot_version", u."valuation_snapshot_sha256", u."market_event_snapshot_id", u."market_event_snapshot_version", u."market_event_snapshot_sha256", u."evidence_bundle_id", u."evidence_bundle_version", u."evidence_bundle_sha256", u."policy_snapshot_id", u."policy_snapshot_version", u."policy_snapshot_sha256", u."unit_ordinal", u."horizon_id", u."eligibility_result", u."ineligible_reason", u."eligibility_policy_version", u."eligibility_policy_sha256", u."eligibility_input_sha256", u."eligibility_receipt_id", u."eligibility_receipt_version", u."eligibility_receipt_sha256"
      FROM dayu_platform.quant_experiment_units AS u
      WHERE u.tenant_id = p_tenant_id
        AND u.experiment_id = p_experiment_id
        AND u.experiment_version = p_experiment_version
      ORDER BY u."tenant_id", u."experiment_id", u."experiment_version", u."decision_batch_id", u."decision_batch_version", u."unit_id", u."unit_version"
  LOOP
    IF v_count = 2147483647 THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    IF v_member.tenant_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.experiment_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.decision_batch_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.unit_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.candidate_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.security_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.input_snapshot_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.valuation_snapshot_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.market_event_snapshot_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.evidence_bundle_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.policy_snapshot_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid OR v_member.eligibility_receipt_id = '00000000-0000-0000-0000-000000000000'::pg_catalog.uuid THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    v_member_fields := '[' ||
      '{"column_name":"tenant_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."tenant_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"experiment_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."experiment_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"experiment_version","value":' ||
      ('{"kind":"I64","value":' || v_member."experiment_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"experiment_config_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."experiment_config_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"decision_batch_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."decision_batch_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"decision_batch_version","value":' ||
      ('{"kind":"I64","value":' || v_member."decision_batch_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"decision_batch_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."decision_batch_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"unit_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."unit_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"unit_version","value":' ||
      ('{"kind":"I64","value":' || v_member."unit_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"unit_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."unit_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"candidate_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."candidate_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"security_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."security_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"input_snapshot_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."input_snapshot_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"input_snapshot_version","value":' ||
      ('{"kind":"I64","value":' || v_member."input_snapshot_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"input_snapshot_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."input_snapshot_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"valuation_snapshot_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."valuation_snapshot_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"valuation_snapshot_version","value":' ||
      ('{"kind":"I64","value":' || v_member."valuation_snapshot_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"valuation_snapshot_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."valuation_snapshot_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"market_event_snapshot_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."market_event_snapshot_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"market_event_snapshot_version","value":' ||
      ('{"kind":"I64","value":' || v_member."market_event_snapshot_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"market_event_snapshot_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."market_event_snapshot_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"evidence_bundle_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."evidence_bundle_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"evidence_bundle_version","value":' ||
      ('{"kind":"I64","value":' || v_member."evidence_bundle_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"evidence_bundle_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."evidence_bundle_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"policy_snapshot_id","value":' ||
      ('{"kind":"UUID","value":"' || v_member."policy_snapshot_id"::pg_catalog.text || '"}') ||
      '}' ||
      ',{"column_name":"policy_snapshot_version","value":' ||
      ('{"kind":"I64","value":' || v_member."policy_snapshot_version"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"policy_snapshot_sha256","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."policy_snapshot_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"unit_ordinal","value":' ||
      ('{"kind":"I32","value":' || v_member."unit_ordinal"::pg_catalog.text || '}') ||
      '}' ||
      ',{"column_name":"horizon_id","value":' ||
      ('{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.convert_to(v_member."horizon_id"::pg_catalog.text, 'UTF8'), 'base64'), pg_catalog.chr(10), '') || '"}') ||
      '}' ||
      ',{"column_name":"eligibility_result","value":' ||
      (CASE WHEN v_member."eligibility_result" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.convert_to(v_member."eligibility_result"::pg_catalog.text, 'UTF8'), 'base64'), pg_catalog.chr(10), '') || '"}' END) ||
      '}' ||
      ',{"column_name":"ineligible_reason","value":' ||
      (CASE WHEN v_member."ineligible_reason" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.convert_to(v_member."ineligible_reason"::pg_catalog.text, 'UTF8'), 'base64'), pg_catalog.chr(10), '') || '"}' END) ||
      '}' ||
      ',{"column_name":"eligibility_policy_version","value":' ||
      (CASE WHEN v_member."eligibility_policy_version" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"I64","value":' || v_member."eligibility_policy_version"::pg_catalog.text || '}' END) ||
      '}' ||
      ',{"column_name":"eligibility_policy_sha256","value":' ||
      (CASE WHEN v_member."eligibility_policy_sha256" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."eligibility_policy_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}' END) ||
      '}' ||
      ',{"column_name":"eligibility_input_sha256","value":' ||
      (CASE WHEN v_member."eligibility_input_sha256" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."eligibility_input_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}' END) ||
      '}' ||
      ',{"column_name":"eligibility_receipt_id","value":' ||
      (CASE WHEN v_member."eligibility_receipt_id" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"UUID","value":"' || v_member."eligibility_receipt_id"::pg_catalog.text || '"}' END) ||
      '}' ||
      ',{"column_name":"eligibility_receipt_version","value":' ||
      (CASE WHEN v_member."eligibility_receipt_version" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"I64","value":' || v_member."eligibility_receipt_version"::pg_catalog.text || '}' END) ||
      '}' ||
      ',{"column_name":"eligibility_receipt_sha256","value":' ||
      (CASE WHEN v_member."eligibility_receipt_sha256" IS NULL THEN '{"kind":"NULL"}' ELSE '{"kind":"TEXT_UTF8","utf8_base64":"' || pg_catalog.replace(pg_catalog.encode(pg_catalog.bpcharsend(v_member."eligibility_receipt_sha256"), 'base64'), pg_catalog.chr(10), '') || '"}' END) ||
      '}' ||
      ']';
    IF v_count <> 0 THEN
      v_members := v_members || ',';
    END IF;
    v_members := v_members || '{"fields":' || v_member_fields || ',"table_ordinal":12}';
    v_count := v_count + 1;
  END LOOP;
  v_body := '{"experiment_fields":' || v_experiment_fields || ',"member_count":' || v_count::pg_catalog.text || ',"members":[' || v_members || ']}';
  -- 所有非固定字符串只通过 UUID/int 的固定 ASCII 输出或 UTF8→Base64 进入 JSON。
  -- CHAR(64) 取 bpcharsend 原字节，原 H CHECK 保证它恰为64个ASCII hex，不作 trim。
  RETURN pg_catalog.encode(pg_catalog.sha256(
    pg_catalog.convert_to('DAYU_EXPERIMENT_FROZEN_UNIT_POPULATION_V1', 'UTF8')
    || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to(v_body, 'UTF8')
  ), 'hex');
END;
$population_v1$;

CREATE FUNCTION dayu_platform.guard_q012_experiment_population_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $population_v1$
DECLARE
  v_key record;
  v_experiment record;
  v_batch record;
BEGIN
  IF TG_TABLE_SCHEMA <> 'dayu_platform' OR TG_TABLE_NAME <> 'quant_experiment_units'
     OR TG_WHEN <> 'BEFORE' OR TG_LEVEL <> 'ROW' OR TG_NARGS <> 0
     OR TG_OP NOT IN ('INSERT','UPDATE','DELETE') THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    -- 原 C12 身份自 materialization 起 immutable；使旧/新实验键不可迁移。
    IF ROW(NEW."tenant_id", NEW."experiment_id", NEW."experiment_version", NEW."experiment_config_sha256", NEW."decision_batch_id", NEW."decision_batch_version", NEW."decision_batch_sha256", NEW."unit_id", NEW."unit_version", NEW."unit_sha256", NEW."candidate_id", NEW."security_id", NEW."input_snapshot_id", NEW."input_snapshot_version", NEW."input_snapshot_sha256", NEW."valuation_snapshot_id", NEW."valuation_snapshot_version", NEW."valuation_snapshot_sha256", NEW."market_event_snapshot_id", NEW."market_event_snapshot_version", NEW."market_event_snapshot_sha256", NEW."evidence_bundle_id", NEW."evidence_bundle_version", NEW."evidence_bundle_sha256", NEW."policy_snapshot_id", NEW."policy_snapshot_version", NEW."policy_snapshot_sha256", NEW."unit_ordinal", NEW."horizon_id")
       IS DISTINCT FROM ROW(OLD."tenant_id", OLD."experiment_id", OLD."experiment_version", OLD."experiment_config_sha256", OLD."decision_batch_id", OLD."decision_batch_version", OLD."decision_batch_sha256", OLD."unit_id", OLD."unit_version", OLD."unit_sha256", OLD."candidate_id", OLD."security_id", OLD."input_snapshot_id", OLD."input_snapshot_version", OLD."input_snapshot_sha256", OLD."valuation_snapshot_id", OLD."valuation_snapshot_version", OLD."valuation_snapshot_sha256", OLD."market_event_snapshot_id", OLD."market_event_snapshot_version", OLD."market_event_snapshot_sha256", OLD."evidence_bundle_id", OLD."evidence_bundle_version", OLD."evidence_bundle_sha256", OLD."policy_snapshot_id", OLD."policy_snapshot_version", OLD."policy_snapshot_sha256", OLD."unit_ordinal", OLD."horizon_id") THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN
    SELECT OLD.tenant_id AS tenant_id, OLD.experiment_id AS experiment_id,
           OLD.experiment_version AS experiment_version, OLD.experiment_config_sha256 AS experiment_config_sha256,
           OLD.decision_batch_id AS decision_batch_id, OLD.decision_batch_version AS decision_batch_version,
           OLD.decision_batch_sha256 AS decision_batch_sha256 INTO v_key;
  ELSE
    SELECT NEW.tenant_id AS tenant_id, NEW.experiment_id AS experiment_id,
           NEW.experiment_version AS experiment_version, NEW.experiment_config_sha256 AS experiment_config_sha256,
           NEW.decision_batch_id AS decision_batch_id, NEW.decision_batch_version AS decision_batch_version,
           NEW.decision_batch_sha256 AS decision_batch_sha256 INTO v_key;
  END IF;
  SELECT e.state, e.experiment_config_sha256 INTO v_experiment
    FROM dayu_platform.quant_experiments AS e
    WHERE e."tenant_id" = v_key."tenant_id"
      AND e."experiment_id" = v_key."experiment_id"
      AND e."experiment_version" = v_key."experiment_version" FOR UPDATE;
  IF NOT FOUND OR v_experiment.experiment_config_sha256 IS DISTINCT FROM v_key.experiment_config_sha256 THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  SELECT b.experiment_config_sha256, b.decision_batch_sha256 INTO v_batch
    FROM dayu_platform.quant_decision_batches AS b
    WHERE b."tenant_id" = v_key."tenant_id"
      AND b."experiment_id" = v_key."experiment_id"
      AND b."experiment_version" = v_key."experiment_version"
      AND b."decision_batch_id" = v_key."decision_batch_id"
      AND b."decision_batch_version" = v_key."decision_batch_version" FOR UPDATE;
  IF NOT FOUND OR v_batch.experiment_config_sha256 IS DISTINCT FROM v_key.experiment_config_sha256
     OR v_batch.decision_batch_sha256 IS DISTINCT FROM v_key.decision_batch_sha256 THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  IF v_experiment.state IN ('FROZEN','EVALUATED') THEN
    IF TG_OP <> 'UPDATE' THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    IF ROW(NEW."tenant_id", NEW."experiment_id", NEW."experiment_version", NEW."experiment_config_sha256", NEW."decision_batch_id", NEW."decision_batch_version", NEW."decision_batch_sha256", NEW."unit_id", NEW."unit_version", NEW."unit_sha256", NEW."candidate_id", NEW."security_id", NEW."input_snapshot_id", NEW."input_snapshot_version", NEW."input_snapshot_sha256", NEW."valuation_snapshot_id", NEW."valuation_snapshot_version", NEW."valuation_snapshot_sha256", NEW."market_event_snapshot_id", NEW."market_event_snapshot_version", NEW."market_event_snapshot_sha256", NEW."evidence_bundle_id", NEW."evidence_bundle_version", NEW."evidence_bundle_sha256", NEW."policy_snapshot_id", NEW."policy_snapshot_version", NEW."policy_snapshot_sha256", NEW."unit_ordinal", NEW."horizon_id", NEW."eligibility_result", NEW."ineligible_reason", NEW."eligibility_policy_version", NEW."eligibility_policy_sha256", NEW."eligibility_input_sha256", NEW."eligibility_receipt_id", NEW."eligibility_receipt_version", NEW."eligibility_receipt_sha256") IS DISTINCT FROM ROW(OLD."tenant_id", OLD."experiment_id", OLD."experiment_version", OLD."experiment_config_sha256", OLD."decision_batch_id", OLD."decision_batch_version", OLD."decision_batch_sha256", OLD."unit_id", OLD."unit_version", OLD."unit_sha256", OLD."candidate_id", OLD."security_id", OLD."input_snapshot_id", OLD."input_snapshot_version", OLD."input_snapshot_sha256", OLD."valuation_snapshot_id", OLD."valuation_snapshot_version", OLD."valuation_snapshot_sha256", OLD."market_event_snapshot_id", OLD."market_event_snapshot_version", OLD."market_event_snapshot_sha256", OLD."evidence_bundle_id", OLD."evidence_bundle_version", OLD."evidence_bundle_sha256", OLD."policy_snapshot_id", OLD."policy_snapshot_version", OLD."policy_snapshot_sha256", OLD."unit_ordinal", OLD."horizon_id", OLD."eligibility_result", OLD."ineligible_reason", OLD."eligibility_policy_version", OLD."eligibility_policy_sha256", OLD."eligibility_input_sha256", OLD."eligibility_receipt_id", OLD."eligibility_receipt_version", OLD."eligibility_receipt_sha256")
       OR NOT ((OLD.unit_state = 'OUTCOME_PENDING' AND NEW.unit_state = 'EVALUATED')
               OR OLD.unit_state = NEW.unit_state) THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$population_v1$;

CREATE FUNCTION dayu_platform.guard_q013_experiment_population_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $population_v1$
DECLARE
  v_experiment record;
BEGIN
  IF TG_TABLE_SCHEMA <> 'dayu_platform' OR TG_TABLE_NAME <> 'quant_decision_batches'
     OR TG_WHEN <> 'BEFORE' OR TG_LEVEL <> 'ROW' OR TG_NARGS <> 0 OR TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  SELECT e.state, e.experiment_config_sha256 INTO v_experiment
    FROM dayu_platform.quant_experiments AS e
    WHERE e."tenant_id" = NEW."tenant_id"
      AND e."experiment_id" = NEW."experiment_id"
      AND e."experiment_version" = NEW."experiment_version" FOR UPDATE;
  IF NOT FOUND OR v_experiment.experiment_config_sha256 IS DISTINCT FROM NEW.experiment_config_sha256
     OR v_experiment.state IN ('FROZEN','EVALUATED') THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  RETURN NEW;
END;
$population_v1$;

CREATE FUNCTION dayu_platform.guard_q010_population_freeze_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $population_v1$
DECLARE
  v_batch record;
  v_member record;
  v_count pg_catalog.int8;
  v_root pg_catalog.text;
BEGIN
  IF TG_TABLE_SCHEMA <> 'dayu_platform' OR TG_TABLE_NAME <> 'quant_experiments'
     OR TG_WHEN <> 'BEFORE' OR TG_LEVEL <> 'ROW' OR TG_NARGS <> 0 OR TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  IF ROW(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version, NEW.experiment_config_sha256)
     IS DISTINCT FROM ROW(OLD.tenant_id, OLD.experiment_id, OLD.experiment_version, OLD.experiment_config_sha256) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  IF OLD.state IN ('FROZEN','EVALUATED') THEN
    IF ROW(NEW.frozen_materialized_unit_count, NEW.frozen_materialized_unit_manifest_root_sha256)
       IS DISTINCT FROM ROW(OLD.frozen_materialized_unit_count, OLD.frozen_materialized_unit_manifest_root_sha256) THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.state NOT IN ('FROZEN','EVALUATED') THEN RETURN NEW; END IF;
  IF OLD.state <> 'RUNNING' OR NEW.state <> 'FROZEN' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  -- 当前 UPDATE 已持有真实10 PK行锁；随后全部13、全部12按完整PK升序。
  FOR v_batch IN
    SELECT b.tenant_id, b.experiment_id, b.experiment_version, b.experiment_config_sha256,
           b.decision_batch_id, b.decision_batch_version, b.input_state, b.execution_state
      FROM dayu_platform.quant_decision_batches AS b
      WHERE b."tenant_id" = NEW."tenant_id"
      AND b."experiment_id" = NEW."experiment_id"
      AND b."experiment_version" = NEW."experiment_version"
      ORDER BY b."tenant_id", b."experiment_id", b."experiment_version", b."decision_batch_id", b."decision_batch_version" FOR UPDATE
  LOOP
    IF v_batch.experiment_config_sha256 IS DISTINCT FROM NEW.experiment_config_sha256
       OR (v_batch.input_state = 'FROZEN'
           AND v_batch.execution_state IN ('ALL_SLOTS_TERMINAL','FAILED_CLOSED')) IS NOT TRUE THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
  END LOOP;
  v_count := 0;
  FOR v_member IN
    SELECT u.tenant_id, u.experiment_id, u.experiment_version, u.experiment_config_sha256,
           u.decision_batch_id, u.decision_batch_version, u.unit_id, u.unit_version, u.unit_state
      FROM dayu_platform.quant_experiment_units AS u
      WHERE u."tenant_id" = NEW."tenant_id"
      AND u."experiment_id" = NEW."experiment_id"
      AND u."experiment_version" = NEW."experiment_version"
      ORDER BY u."tenant_id", u."experiment_id", u."experiment_version", u."decision_batch_id", u."decision_batch_version", u."unit_id", u."unit_version" FOR UPDATE
  LOOP
    IF v_member.experiment_config_sha256 IS DISTINCT FROM NEW.experiment_config_sha256
       OR (v_member.unit_state IN ('OUTCOME_PENDING','EVALUATED')) IS NOT TRUE
       OR v_count = 2147483647 THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    v_count := v_count + 1;
  END LOOP;
  v_root := dayu_platform.experiment_frozen_unit_population_root_v1(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version);
  IF NEW.frozen_materialized_unit_count IS DISTINCT FROM v_count
     OR NEW.frozen_materialized_unit_manifest_root_sha256 IS DISTINCT FROM v_root THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  RETURN NEW;
END;
$population_v1$;

CREATE FUNCTION dayu_platform.guard_experiment_population_frozen_exact_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $population_v1$
DECLARE
  v_key record;
  v_experiment record;
  v_batch record;
  v_member record;
  v_count pg_catalog.int8;
  v_root pg_catalog.text;
BEGIN
  IF TG_TABLE_SCHEMA <> 'dayu_platform'
     OR TG_TABLE_NAME NOT IN ('quant_experiments','quant_experiment_units','quant_decision_batches')
     OR TG_WHEN <> 'AFTER' OR TG_LEVEL <> 'ROW' OR TG_NARGS <> 0
     OR TG_OP NOT IN ('INSERT','UPDATE','DELETE') THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  -- OLD/NEW仅提供受影响PK；所有相位/count/root/成员均从最终事务状态重读。
  FOR v_key IN
    SELECT k.tenant_id, k.experiment_id, k.experiment_version
      FROM (
        SELECT OLD.tenant_id AS tenant_id, OLD.experiment_id AS experiment_id,
               OLD.experiment_version AS experiment_version WHERE TG_OP <> 'INSERT'
        UNION
        SELECT NEW.tenant_id AS tenant_id, NEW.experiment_id AS experiment_id,
               NEW.experiment_version AS experiment_version WHERE TG_OP <> 'DELETE'
      ) AS k
      ORDER BY k.tenant_id, k.experiment_id, k.experiment_version
  LOOP
    SELECT e.tenant_id, e.experiment_id, e.experiment_version, e.experiment_config_sha256,
           e.state, e.frozen_materialized_unit_count, e.frozen_materialized_unit_manifest_root_sha256
      INTO v_experiment FROM dayu_platform.quant_experiments AS e
      WHERE e."tenant_id" = v_key."tenant_id"
      AND e."experiment_id" = v_key."experiment_id"
      AND e."experiment_version" = v_key."experiment_version" FOR UPDATE;
    IF NOT FOUND THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    IF v_experiment.state NOT IN ('FROZEN','EVALUATED') THEN CONTINUE; END IF;
  FOR v_batch IN
    SELECT b.tenant_id, b.experiment_id, b.experiment_version, b.experiment_config_sha256,
           b.decision_batch_id, b.decision_batch_version, b.input_state, b.execution_state
      FROM dayu_platform.quant_decision_batches AS b
      WHERE b."tenant_id" = v_experiment."tenant_id"
      AND b."experiment_id" = v_experiment."experiment_id"
      AND b."experiment_version" = v_experiment."experiment_version"
      ORDER BY b."tenant_id", b."experiment_id", b."experiment_version", b."decision_batch_id", b."decision_batch_version" FOR UPDATE
  LOOP
    IF v_batch.experiment_config_sha256 IS DISTINCT FROM v_experiment.experiment_config_sha256
       OR (v_batch.input_state = 'FROZEN'
           AND v_batch.execution_state IN ('ALL_SLOTS_TERMINAL','FAILED_CLOSED')) IS NOT TRUE THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
  END LOOP;
  v_count := 0;
  FOR v_member IN
    SELECT u.tenant_id, u.experiment_id, u.experiment_version, u.experiment_config_sha256,
           u.decision_batch_id, u.decision_batch_version, u.unit_id, u.unit_version, u.unit_state
      FROM dayu_platform.quant_experiment_units AS u
      WHERE u."tenant_id" = v_experiment."tenant_id"
      AND u."experiment_id" = v_experiment."experiment_id"
      AND u."experiment_version" = v_experiment."experiment_version"
      ORDER BY u."tenant_id", u."experiment_id", u."experiment_version", u."decision_batch_id", u."decision_batch_version", u."unit_id", u."unit_version" FOR UPDATE
  LOOP
    IF v_member.experiment_config_sha256 IS DISTINCT FROM v_experiment.experiment_config_sha256
       OR (v_member.unit_state IN ('OUTCOME_PENDING','EVALUATED')) IS NOT TRUE
       OR v_count = 2147483647 THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    v_count := v_count + 1;
  END LOOP;
    v_root := dayu_platform.experiment_frozen_unit_population_root_v1(v_key.tenant_id, v_key.experiment_id, v_key.experiment_version);
    IF v_experiment.frozen_materialized_unit_count IS DISTINCT FROM v_count
       OR v_experiment.frozen_materialized_unit_manifest_root_sha256 IS DISTINCT FROM v_root THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
  END LOOP;
  RETURN NULL;
END;
$population_v1$;
