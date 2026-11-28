-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q010_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q010$
BEGIN
    -- 参数：无显式参数；仅本表 BEFORE UPDATE/DELETE 的 OLD/NEW。
    -- 返回：合法行内推进返回 NEW；跨表业务证明仍由固定 owner/family 完成。
    -- 异常：NULL 谓词、越界推进、不可变字段漂移或 DELETE 均拒绝。
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ROW(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version, NEW.experiment_config_sha256, NEW.policy_snapshot_id, NEW.policy_snapshot_version, NEW.policy_snapshot_sha256, NEW.cost_base_currency, NEW.eligibility_sha256, NEW.assignment_mode, NEW.horizon_id, NEW.minimum_window_seconds, NEW.stop_policy_sha256, NEW.cost_allocation_policy_version, NEW.cost_allocation_policy_sha256, NEW.cost_recipient_manifest_sha256, NEW.shared_pool_recipient_id, NEW.shared_pool_recipient_sha256, NEW.shared_pool_weight_ppm, NEW.positive_cost_weight_recipient_count, NEW.created_at) IS DISTINCT FROM ROW(OLD.tenant_id, OLD.experiment_id, OLD.experiment_version, OLD.experiment_config_sha256, OLD.policy_snapshot_id, OLD.policy_snapshot_version, OLD.policy_snapshot_sha256, OLD.cost_base_currency, OLD.eligibility_sha256, OLD.assignment_mode, OLD.horizon_id, OLD.minimum_window_seconds, OLD.stop_policy_sha256, OLD.cost_allocation_policy_version, OLD.cost_allocation_policy_sha256, OLD.cost_recipient_manifest_sha256, OLD.shared_pool_recipient_id, OLD.shared_pool_recipient_sha256, OLD.shared_pool_weight_ppm, OLD.positive_cost_weight_recipient_count, OLD.created_at) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.row_version = OLD.row_version + 1) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ((OLD.state = 'DRAFT' AND NEW.state = 'ADMITTED') OR (OLD.state = 'ADMITTED' AND NEW.state = 'RUNNING') OR (OLD.state = 'RUNNING' AND NEW.state = 'FROZEN') OR (OLD.state = 'FROZEN' AND NEW.state = 'EVALUATED')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (CASE WHEN NEW.state IN ('ADMITTED','RUNNING') THEN OLD.frozen_materialized_unit_count IS NULL AND OLD.frozen_materialized_unit_manifest_root_sha256 IS NULL AND NEW.frozen_materialized_unit_count IS NULL AND NEW.frozen_materialized_unit_manifest_root_sha256 IS NULL WHEN OLD.state = 'RUNNING' AND NEW.state = 'FROZEN' THEN OLD.frozen_materialized_unit_count IS NULL AND OLD.frozen_materialized_unit_manifest_root_sha256 IS NULL AND NEW.frozen_materialized_unit_count IS NOT NULL AND NEW.frozen_materialized_unit_manifest_root_sha256 IS NOT NULL AND NEW.frozen_materialized_unit_count >= 0 WHEN OLD.state = 'FROZEN' AND NEW.state = 'EVALUATED' THEN OLD.frozen_materialized_unit_count IS NOT NULL AND OLD.frozen_materialized_unit_manifest_root_sha256 IS NOT NULL AND ROW(NEW.frozen_materialized_unit_count, NEW.frozen_materialized_unit_manifest_root_sha256) IS NOT DISTINCT FROM ROW(OLD.frozen_materialized_unit_count, OLD.frozen_materialized_unit_manifest_root_sha256) ELSE FALSE END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    RETURN NEW;
END;
$q010$;
ALTER FUNCTION "dayu_platform"."guard_q010_storage_v1"() OWNER TO "dayu_platform_function_owner";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q010_storage_v1"() FROM PUBLIC;
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q010_storage_v1"() FROM "dayu_platform_app";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q010_storage_v1"() FROM "dayu_platform_audit";
CREATE TRIGGER "tr_q010_storage_v1" BEFORE UPDATE OR DELETE ON "dayu_platform"."quant_experiments" FOR EACH ROW EXECUTE FUNCTION "dayu_platform"."guard_q010_storage_v1"();
