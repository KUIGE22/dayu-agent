-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q012_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q012$
BEGIN
    -- 参数：无显式参数；仅本表 BEFORE UPDATE/DELETE 的 OLD/NEW。
    -- 返回：合法行内推进返回 NEW；跨表业务证明仍由固定 owner/family 完成。
    -- 异常：NULL 谓词、越界推进、不可变字段漂移或 DELETE 均拒绝。
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ROW(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version, NEW.experiment_config_sha256, NEW.decision_batch_id, NEW.decision_batch_version, NEW.decision_batch_sha256, NEW.unit_id, NEW.unit_version, NEW.unit_sha256, NEW.candidate_id, NEW.security_id, NEW.input_snapshot_id, NEW.input_snapshot_version, NEW.input_snapshot_sha256, NEW.valuation_snapshot_id, NEW.valuation_snapshot_version, NEW.valuation_snapshot_sha256, NEW.market_event_snapshot_id, NEW.market_event_snapshot_version, NEW.market_event_snapshot_sha256, NEW.evidence_bundle_id, NEW.evidence_bundle_version, NEW.evidence_bundle_sha256, NEW.policy_snapshot_id, NEW.policy_snapshot_version, NEW.policy_snapshot_sha256, NEW.unit_ordinal, NEW.horizon_id, NEW.created_at) IS DISTINCT FROM ROW(OLD.tenant_id, OLD.experiment_id, OLD.experiment_version, OLD.experiment_config_sha256, OLD.decision_batch_id, OLD.decision_batch_version, OLD.decision_batch_sha256, OLD.unit_id, OLD.unit_version, OLD.unit_sha256, OLD.candidate_id, OLD.security_id, OLD.input_snapshot_id, OLD.input_snapshot_version, OLD.input_snapshot_sha256, OLD.valuation_snapshot_id, OLD.valuation_snapshot_version, OLD.valuation_snapshot_sha256, OLD.market_event_snapshot_id, OLD.market_event_snapshot_version, OLD.market_event_snapshot_sha256, OLD.evidence_bundle_id, OLD.evidence_bundle_version, OLD.evidence_bundle_sha256, OLD.policy_snapshot_id, OLD.policy_snapshot_version, OLD.policy_snapshot_sha256, OLD.unit_ordinal, OLD.horizon_id, OLD.created_at) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.row_version = OLD.row_version + 1) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ((OLD.unit_state = 'MATERIALIZED' AND NEW.unit_state IN ('ELIGIBLE','INELIGIBLE')) OR ((OLD.unit_state IN ('ELIGIBLE','INELIGIBLE') AND NEW.unit_state = 'DECIDED') OR (OLD.unit_state = 'DECIDED' AND NEW.unit_state = 'OUTCOME_PENDING') OR (OLD.unit_state = 'OUTCOME_PENDING' AND NEW.unit_state = 'EVALUATED'))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (CASE WHEN OLD.unit_state = 'MATERIALIZED' AND NEW.unit_state IN ('ELIGIBLE','INELIGIBLE') THEN OLD.eligibility_result IS NULL AND OLD.ineligible_reason IS NULL AND OLD.eligibility_policy_version IS NULL AND OLD.eligibility_policy_sha256 IS NULL AND OLD.eligibility_input_sha256 IS NULL AND OLD.eligibility_receipt_id IS NULL AND OLD.eligibility_receipt_version IS NULL AND OLD.eligibility_receipt_sha256 IS NULL AND NEW.eligibility_result IS NOT NULL AND NEW.eligibility_policy_version IS NOT NULL AND NEW.eligibility_policy_sha256 IS NOT NULL AND NEW.eligibility_input_sha256 IS NOT NULL AND NEW.eligibility_receipt_id IS NOT NULL AND NEW.eligibility_receipt_version IS NOT NULL AND NEW.eligibility_receipt_sha256 IS NOT NULL AND NEW.eligibility_policy_version > 0 AND NEW.eligibility_receipt_version = 1 AND ((NEW.unit_state = 'ELIGIBLE' AND NEW.eligibility_result = 'ELIGIBLE' AND NEW.ineligible_reason IS NULL) OR (NEW.unit_state = 'INELIGIBLE' AND NEW.eligibility_result = 'INELIGIBLE' AND NEW.ineligible_reason IS NOT NULL)) ELSE ROW(NEW.eligibility_result, NEW.ineligible_reason, NEW.eligibility_policy_version, NEW.eligibility_policy_sha256, NEW.eligibility_input_sha256, NEW.eligibility_receipt_id, NEW.eligibility_receipt_version, NEW.eligibility_receipt_sha256) IS NOT DISTINCT FROM ROW(OLD.eligibility_result, OLD.ineligible_reason, OLD.eligibility_policy_version, OLD.eligibility_policy_sha256, OLD.eligibility_input_sha256, OLD.eligibility_receipt_id, OLD.eligibility_receipt_version, OLD.eligibility_receipt_sha256) END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (CASE WHEN NEW.unit_state IN ('ELIGIBLE','INELIGIBLE') THEN NEW.last_transition_source_kind = 'ELIGIBILITY_RESOLUTION' WHEN NEW.unit_state = 'DECIDED' AND NEW.eligibility_result = 'ELIGIBLE' THEN NEW.last_transition_source_kind = 'ELIGIBLE_DECISION' WHEN NEW.unit_state = 'DECIDED' AND NEW.eligibility_result = 'INELIGIBLE' THEN NEW.last_transition_source_kind = 'INELIGIBLE_DECISION' WHEN NEW.unit_state = 'OUTCOME_PENDING' THEN NEW.last_transition_source_kind = 'CHECKPOINT_COMPLETION' WHEN NEW.unit_state = 'EVALUATED' THEN NEW.last_transition_source_kind = 'OUTCOME_COMPLETION' ELSE FALSE END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.transition_source_manifest_sha256 IS NOT NULL AND ((NEW.unit_state = 'EVALUATED' AND NEW.evaluated_at IS NOT NULL) OR (NEW.unit_state <> 'EVALUATED' AND NEW.evaluated_at IS NULL))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    RETURN NEW;
END;
$q012$;
ALTER FUNCTION "dayu_platform"."guard_q012_storage_v1"() OWNER TO "dayu_platform_function_owner";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_storage_v1"() FROM PUBLIC;
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_storage_v1"() FROM "dayu_platform_app";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q012_storage_v1"() FROM "dayu_platform_audit";
CREATE TRIGGER "tr_q012_storage_v1" BEFORE UPDATE OR DELETE ON "dayu_platform"."quant_experiment_units" FOR EACH ROW EXECUTE FUNCTION "dayu_platform"."guard_q012_storage_v1"();
