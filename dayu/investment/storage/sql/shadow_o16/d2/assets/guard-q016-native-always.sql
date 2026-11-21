-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q016_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q016$
BEGIN
    -- 参数：无显式参数；仅本表 BEFORE UPDATE/DELETE 的 OLD/NEW。
    -- 返回：合法行内推进返回 NEW；跨表业务证明仍由固定 owner/family 完成。
    -- 异常：NULL 谓词、越界推进、不可变字段漂移或 DELETE 均拒绝。
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ROW(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version, NEW.experiment_config_sha256, NEW.arm_id, NEW.arm_code, NEW.portfolio_id, NEW.portfolio_version, NEW.portfolio_sha256, NEW.cash_account_id, NEW.currency, NEW.creation_origin, NEW.created_decision_batch_id, NEW.created_decision_batch_version, NEW.created_decision_batch_sha256, NEW.created_unit_id, NEW.created_unit_version, NEW.created_unit_sha256, NEW.created_candidate_id, NEW.created_security_id, NEW.created_execution_window_id, NEW.created_effect_kind, NEW.created_effect_ordinal, NEW.created_effect_bundle_id, NEW.created_effect_bundle_version, NEW.created_effect_bundle_sha256, NEW.created_at) IS DISTINCT FROM ROW(OLD.tenant_id, OLD.experiment_id, OLD.experiment_version, OLD.experiment_config_sha256, OLD.arm_id, OLD.arm_code, OLD.portfolio_id, OLD.portfolio_version, OLD.portfolio_sha256, OLD.cash_account_id, OLD.currency, OLD.creation_origin, OLD.created_decision_batch_id, OLD.created_decision_batch_version, OLD.created_decision_batch_sha256, OLD.created_unit_id, OLD.created_unit_version, OLD.created_unit_sha256, OLD.created_candidate_id, OLD.created_security_id, OLD.created_execution_window_id, OLD.created_effect_kind, OLD.created_effect_ordinal, OLD.created_effect_bundle_id, OLD.created_effect_bundle_version, OLD.created_effect_bundle_sha256, OLD.created_at) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.row_version = OLD.row_version + 1) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.last_decision_batch_id IS NOT NULL AND NEW.last_decision_batch_version IS NOT NULL AND NEW.last_decision_batch_sha256 IS NOT NULL AND NEW.last_unit_id IS NOT NULL AND NEW.last_unit_version IS NOT NULL AND NEW.last_unit_sha256 IS NOT NULL AND NEW.last_candidate_id IS NOT NULL AND NEW.last_security_id IS NOT NULL AND NEW.last_execution_window_id IS NOT NULL AND NEW.last_effect_kind IS NOT NULL AND NEW.last_effect_ordinal IS NOT NULL AND NEW.last_effect_bundle_id IS NOT NULL AND NEW.last_effect_bundle_version IS NOT NULL AND NEW.last_effect_bundle_sha256 IS NOT NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.ledger_cursor = OLD.ledger_cursor + 1 AND NEW.reserved_minor >= 0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    RETURN NEW;
END;
$q016$;
ALTER FUNCTION "dayu_platform"."guard_q016_storage_v1"() OWNER TO "dayu_platform_function_owner";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q016_storage_v1"() FROM PUBLIC;
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q016_storage_v1"() FROM "dayu_platform_app";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q016_storage_v1"() FROM "dayu_platform_audit";
CREATE TRIGGER "tr_q016_storage_v1" BEFORE UPDATE OR DELETE ON "dayu_platform"."shadow_cash_accounts" FOR EACH ROW EXECUTE FUNCTION "dayu_platform"."guard_q016_storage_v1"();

ALTER TABLE dayu_platform.shadow_cash_accounts ENABLE ALWAYS TRIGGER tr_q016_storage_v1;
