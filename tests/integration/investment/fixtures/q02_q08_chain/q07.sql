CREATE FUNCTION dayu_platform.guard_q007_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q007_storage_v1$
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
      NEW.evidence_bundle_id,
      NEW.evidence_bundle_version,
      NEW.expected_item_count,
      NEW.manifest_bytes,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.evidence_bundle_id,
      OLD.evidence_bundle_version,
      OLD.expected_item_count,
      OLD.manifest_bytes,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q007_storage_v1$;

ALTER FUNCTION dayu_platform.guard_q007_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q007_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q007_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_evidence_bundles
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q007_storage_v1();
