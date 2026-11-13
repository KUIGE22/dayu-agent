CREATE FUNCTION dayu_platform.guard_q003_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q003_storage_v1$
BEGIN
  -- 参数：正常行级 UPDATE/DELETE 的 OLD/NEW；返回：合法封存后的 NEW。
  -- 异常：23514 / QUANT_STORAGE_PROFILE_VIOLATION；不读取或写入其它表。
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF (OLD.state = 'DRAFT'
      AND OLD.row_version = 0
      AND OLD.sealed_at IS NULL
      AND NEW.state = 'SEALED'
      AND NEW.row_version = 1
      AND NEW.sealed_at IS NOT NULL
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF ROW(
      NEW.tenant_id,
      NEW.data_snapshot_id,
      NEW.data_snapshot_version,
      NEW.artifact_id,
      NEW.artifact_version,
      NEW.artifact_content_sha256,
      NEW.as_of_at,
      NEW.cutoff_at,
      NEW.calendar_snapshot_sha256,
      NEW.timezone_name,
      NEW.corporate_action_policy_sha256,
      NEW.manifest_bytes,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.data_snapshot_id,
      OLD.data_snapshot_version,
      OLD.artifact_id,
      OLD.artifact_version,
      OLD.artifact_content_sha256,
      OLD.as_of_at,
      OLD.cutoff_at,
      OLD.calendar_snapshot_sha256,
      OLD.timezone_name,
      OLD.corporate_action_policy_sha256,
      OLD.manifest_bytes,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q003_storage_v1$;

CREATE FUNCTION dayu_platform.guard_q004_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q004_storage_v1$
BEGIN
  -- 参数：正常行级 UPDATE/DELETE 的 OLD/NEW；返回：合法封存后的 NEW。
  -- 异常：23514 / QUANT_STORAGE_PROFILE_VIOLATION；不读取或写入其它表。
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF (OLD.state = 'DRAFT'
      AND OLD.row_version = 0
      AND OLD.sealed_at IS NULL
      AND NEW.state = 'SEALED'
      AND NEW.row_version = 1
      AND NEW.sealed_at IS NOT NULL
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF ROW(
      NEW.tenant_id,
      NEW.market_event_snapshot_id,
      NEW.market_event_snapshot_version,
      NEW.artifact_id,
      NEW.artifact_version,
      NEW.artifact_content_sha256,
      NEW.as_of_at,
      NEW.cutoff_at,
      NEW.calendar_snapshot_sha256,
      NEW.event_policy_sha256,
      NEW.manifest_bytes,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.market_event_snapshot_id,
      OLD.market_event_snapshot_version,
      OLD.artifact_id,
      OLD.artifact_version,
      OLD.artifact_content_sha256,
      OLD.as_of_at,
      OLD.cutoff_at,
      OLD.calendar_snapshot_sha256,
      OLD.event_policy_sha256,
      OLD.manifest_bytes,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q004_storage_v1$;

CREATE FUNCTION dayu_platform.guard_q005_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q005_storage_v1$
BEGIN
  -- 参数：正常行级 UPDATE/DELETE 的 OLD/NEW；返回：合法封存后的 NEW。
  -- 异常：23514 / QUANT_STORAGE_PROFILE_VIOLATION；不读取或写入其它表。
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF (OLD.state = 'DRAFT'
      AND OLD.row_version = 0
      AND OLD.sealed_at IS NULL
      AND NEW.state = 'SEALED'
      AND NEW.row_version = 1
      AND NEW.sealed_at IS NOT NULL
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF ROW(
      NEW.tenant_id,
      NEW.input_snapshot_id,
      NEW.input_snapshot_version,
      NEW.data_snapshot_id,
      NEW.data_snapshot_version,
      NEW.data_snapshot_sha256,
      NEW.market_event_snapshot_id,
      NEW.market_event_snapshot_version,
      NEW.market_event_snapshot_sha256,
      NEW.input_schema_name,
      NEW.input_schema_version,
      NEW.manifest_bytes,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.input_snapshot_id,
      OLD.input_snapshot_version,
      OLD.data_snapshot_id,
      OLD.data_snapshot_version,
      OLD.data_snapshot_sha256,
      OLD.market_event_snapshot_id,
      OLD.market_event_snapshot_version,
      OLD.market_event_snapshot_sha256,
      OLD.input_schema_name,
      OLD.input_schema_version,
      OLD.manifest_bytes,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q005_storage_v1$;

CREATE FUNCTION dayu_platform.guard_q006_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q006_storage_v1$
BEGIN
  -- 参数：正常行级 UPDATE/DELETE 的 OLD/NEW；返回：合法封存后的 NEW。
  -- 异常：23514 / QUANT_STORAGE_PROFILE_VIOLATION；不读取或写入其它表。
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF (OLD.state = 'DRAFT'
      AND OLD.row_version = 0
      AND OLD.sealed_at IS NULL
      AND NEW.state = 'SEALED'
      AND NEW.row_version = 1
      AND NEW.sealed_at IS NOT NULL
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  IF ROW(
      NEW.tenant_id,
      NEW.valuation_snapshot_id,
      NEW.valuation_snapshot_version,
      NEW.input_snapshot_id,
      NEW.input_snapshot_version,
      NEW.input_snapshot_sha256,
      NEW.market_event_snapshot_id,
      NEW.market_event_snapshot_version,
      NEW.market_event_snapshot_sha256,
      NEW.valuation_method,
      NEW.currency,
      NEW.values_bytes,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.valuation_snapshot_id,
      OLD.valuation_snapshot_version,
      OLD.input_snapshot_id,
      OLD.input_snapshot_version,
      OLD.input_snapshot_sha256,
      OLD.market_event_snapshot_id,
      OLD.market_event_snapshot_version,
      OLD.market_event_snapshot_sha256,
      OLD.valuation_method,
      OLD.currency,
      OLD.values_bytes,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q006_storage_v1$;

ALTER FUNCTION dayu_platform.guard_q003_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q003_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q003_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_data_snapshots
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q003_storage_v1();

ALTER FUNCTION dayu_platform.guard_q004_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q004_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q004_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_market_event_snapshots
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q004_storage_v1();

ALTER FUNCTION dayu_platform.guard_q005_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q005_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q005_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_input_snapshots
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q005_storage_v1();

ALTER FUNCTION dayu_platform.guard_q006_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q006_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q006_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_valuation_snapshots
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q006_storage_v1();
