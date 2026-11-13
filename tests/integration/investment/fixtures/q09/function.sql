CREATE FUNCTION dayu_platform.guard_q009_storage_v1()
RETURNS pg_catalog.trigger
LANGUAGE plpgsql
VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog,dayu_platform
SET row_security = on
AS $q009_storage_v1$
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
      NEW.policy_snapshot_id,
      NEW.policy_snapshot_version,
      NEW.policy_bytes,
      NEW.lot_rounding,
      NEW.caution_cap_ppm,
      NEW.currency,
      NEW.fee_tax_slippage_sha256,
      NEW.risk_t1_fallback_sha256,
      NEW.threshold_policy_version,
      NEW.threshold_policy_sha256,
      NEW.return_method_version,
      NEW.return_window_seconds,
      NEW.return_anchor_kind,
      NEW.return_anchor_timezone,
      NEW.brief_policy_version,
      NEW.brief_policy_sha256,
      NEW.billing_limitation_mode,
      NEW.created_at
    ) IS DISTINCT FROM ROW(
      OLD.tenant_id,
      OLD.policy_snapshot_id,
      OLD.policy_snapshot_version,
      OLD.policy_bytes,
      OLD.lot_rounding,
      OLD.caution_cap_ppm,
      OLD.currency,
      OLD.fee_tax_slippage_sha256,
      OLD.risk_t1_fallback_sha256,
      OLD.threshold_policy_version,
      OLD.threshold_policy_sha256,
      OLD.return_method_version,
      OLD.return_window_seconds,
      OLD.return_anchor_kind,
      OLD.return_anchor_timezone,
      OLD.brief_policy_version,
      OLD.brief_policy_sha256,
      OLD.billing_limitation_mode,
      OLD.created_at
    ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
  END IF;
  RETURN NEW;
END;
$q009_storage_v1$;
