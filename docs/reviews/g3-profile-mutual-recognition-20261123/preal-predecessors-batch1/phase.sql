CREATE FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q011_phase$
DECLARE
  v_parent_phase pg_catalog.text;
BEGIN
  -- 参数：固定 child 的 NEW/OLD；返回：父相位及完整身份匹配的 NEW。
  -- 异常：固定23514；仅按字面量父键读取并取得行锁，不修改关系。
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  SELECT p."state" INTO v_parent_phase
    FROM "dayu_platform"."quant_experiments" AS p
    WHERE p."tenant_id" = NEW."tenant_id"
      AND p."experiment_id" = NEW."experiment_id"
      AND p."experiment_version" = NEW."experiment_version"
      AND p."experiment_config_sha256" = NEW."experiment_config_sha256"
    FOR UPDATE;
  IF NOT FOUND OR v_parent_phase IS DISTINCT FROM 'DRAFT' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  RETURN NEW;
END;
$q011_phase$;

CREATE FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q012_phase$
DECLARE
  v_parent_phase pg_catalog.text;
  v_experiment_state pg_catalog.text;
  v_experiment_config_sha256 pg_catalog.bpchar(64);
BEGIN
  -- 参数：固定 child 的 NEW/OLD；返回：父相位及完整身份匹配的 NEW。
  -- 异常：固定23514；仅按字面量父键读取并取得行锁，不修改关系。
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  SELECT e.state,e.experiment_config_sha256
    INTO v_experiment_state,v_experiment_config_sha256
    FROM "dayu_platform"."quant_experiments" AS e
    WHERE e."tenant_id" = NEW."tenant_id"
      AND e."experiment_id" = NEW."experiment_id"
      AND e."experiment_version" = NEW."experiment_version"
    FOR UPDATE;
  IF NOT FOUND OR v_experiment_config_sha256 IS DISTINCT FROM NEW.experiment_config_sha256
     OR (v_experiment_state IN ('ADMITTED','RUNNING')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  SELECT p."input_state" INTO v_parent_phase
    FROM "dayu_platform"."quant_decision_batches" AS p
    WHERE p."tenant_id" = NEW."tenant_id"
      AND p."experiment_id" = NEW."experiment_id"
      AND p."experiment_version" = NEW."experiment_version"
      AND p."experiment_config_sha256" = NEW."experiment_config_sha256"
      AND p."decision_batch_id" = NEW."decision_batch_id"
      AND p."decision_batch_version" = NEW."decision_batch_version"
      AND p."decision_batch_sha256" = NEW."decision_batch_sha256"
    FOR UPDATE;
  IF NOT FOUND OR v_parent_phase IS DISTINCT FROM 'MATERIALIZING' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  RETURN NEW;
END;
$q012_phase$;

CREATE FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q014_phase$
DECLARE
  v_parent_phase pg_catalog.text;
  v_experiment_state pg_catalog.text;
  v_experiment_config_sha256 pg_catalog.bpchar(64);
  v_unit_eligible pg_catalog.bool;
BEGIN
  -- 参数：固定 child 的 NEW/OLD；返回：父相位及完整身份匹配的 NEW。
  -- 异常：固定23514；仅按字面量父键读取并取得行锁，不修改关系。
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  SELECT e.state,e.experiment_config_sha256
    INTO v_experiment_state,v_experiment_config_sha256
    FROM "dayu_platform"."quant_experiments" AS e
    WHERE e."tenant_id" = NEW."tenant_id"
      AND e."experiment_id" = NEW."experiment_id"
      AND e."experiment_version" = NEW."experiment_version"
    FOR UPDATE;
  IF NOT FOUND OR v_experiment_config_sha256 IS DISTINCT FROM NEW.experiment_config_sha256
     OR (v_experiment_state IN ('ADMITTED','RUNNING')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
  END IF;
  SELECT p."input_state" INTO v_parent_phase
    FROM "dayu_platform"."quant_decision_batches" AS p
    WHERE p."tenant_id" = NEW."tenant_id"
      AND p."experiment_id" = NEW."experiment_id"
      AND p."experiment_version" = NEW."experiment_version"
      AND p."experiment_config_sha256" = NEW."experiment_config_sha256"
      AND p."decision_batch_id" = NEW."decision_batch_id"
      AND p."decision_batch_version" = NEW."decision_batch_version"
      AND p."decision_batch_sha256" = NEW."decision_batch_sha256"
    FOR UPDATE;
  IF NOT FOUND OR v_parent_phase IS DISTINCT FROM 'MATERIALIZING' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  SELECT (
      u."unit_state" = 'ELIGIBLE'
      AND u."eligibility_result" = 'ELIGIBLE'
      AND u."ineligible_reason" IS NULL
      AND u."eligibility_policy_version" > 0
      AND u."eligibility_policy_sha256" IS NOT NULL
      AND u."eligibility_input_sha256" IS NOT NULL
      AND u."eligibility_receipt_id" IS NOT NULL
      AND u."eligibility_receipt_version" = 1
      AND u."eligibility_receipt_sha256" IS NOT NULL
    ) INTO v_unit_eligible
    FROM "dayu_platform"."quant_experiment_units" AS u
    WHERE u."tenant_id" = NEW."tenant_id"
      AND u."experiment_id" = NEW."experiment_id"
      AND u."experiment_version" = NEW."experiment_version"
      AND u."experiment_config_sha256" = NEW."experiment_config_sha256"
      AND u."decision_batch_id" = NEW."decision_batch_id"
      AND u."decision_batch_version" = NEW."decision_batch_version"
      AND u."decision_batch_sha256" = NEW."decision_batch_sha256"
      AND u."unit_id" = NEW."unit_id"
      AND u."unit_version" = NEW."unit_version"
      AND u."unit_sha256" = NEW."unit_sha256"
      AND u."candidate_id" = NEW."candidate_id"
      AND u."security_id" = NEW."security_id"
    FOR UPDATE;
  IF NOT FOUND OR v_unit_eligible IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
  END IF;
  RETURN NEW;
END;
$q014_phase$;

ALTER FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"() OWNER TO "dayu_platform_function_owner";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"() FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"() FROM "dayu_platform_app";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"() FROM "dayu_platform_audit";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","state") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

GRANT UPDATE ("row_version") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

CREATE TRIGGER "tr_q011_parent_phase_v1"
BEFORE INSERT
ON "dayu_platform"."quant_experiment_arms"
FOR EACH ROW
EXECUTE FUNCTION "dayu_platform"."guard_q011_parent_phase_v1"();

ALTER FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"() OWNER TO "dayu_platform_function_owner";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"() FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"() FROM "dayu_platform_app";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"() FROM "dayu_platform_audit";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","state") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

GRANT UPDATE ("row_version") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","decision_batch_id","decision_batch_version","decision_batch_sha256","input_state") ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_function_owner";

GRANT UPDATE ("input_row_version") ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_function_owner";

CREATE TRIGGER "tr_q012_parent_phase_v1"
BEFORE INSERT
ON "dayu_platform"."quant_experiment_units"
FOR EACH ROW
EXECUTE FUNCTION "dayu_platform"."guard_q012_parent_phase_v1"();

ALTER FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"() OWNER TO "dayu_platform_function_owner";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"() FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"() FROM "dayu_platform_app";

REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"() FROM "dayu_platform_audit";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","state") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

GRANT UPDATE ("row_version") ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_function_owner";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","decision_batch_id","decision_batch_version","decision_batch_sha256","input_state") ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_function_owner";

GRANT UPDATE ("input_row_version") ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_function_owner";

GRANT SELECT ("tenant_id","experiment_id","experiment_version","experiment_config_sha256","decision_batch_id","decision_batch_version","decision_batch_sha256","unit_id","unit_version","unit_sha256","candidate_id","security_id",
    "unit_state","eligibility_result","ineligible_reason","eligibility_policy_version","eligibility_policy_sha256",
    "eligibility_input_sha256","eligibility_receipt_id","eligibility_receipt_version","eligibility_receipt_sha256")
    ON TABLE "dayu_platform"."quant_experiment_units" TO "dayu_platform_function_owner";

GRANT UPDATE ("row_version") ON TABLE "dayu_platform"."quant_experiment_units" TO "dayu_platform_function_owner";

CREATE TRIGGER "tr_q014_parent_phase_v1"
BEFORE INSERT
ON "dayu_platform"."quant_decision_slots"
FOR EACH ROW
EXECUTE FUNCTION "dayu_platform"."guard_q014_parent_phase_v1"();
