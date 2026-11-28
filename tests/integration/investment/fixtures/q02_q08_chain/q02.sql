-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q002_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q002$
BEGIN
    -- 参数：无显式参数；仅本表 BEFORE UPDATE/DELETE 的 OLD/NEW。
    -- 返回：合法行内推进返回 NEW；跨表业务证明仍由固定 owner/family 完成。
    -- 异常：NULL 谓词、越界推进、不可变字段漂移或 DELETE 均拒绝。
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ROW(NEW.tenant_id, NEW.artifact_id, NEW.artifact_version, NEW.artifact_content_sha256, NEW.schema_name, NEW.schema_version, NEW.media_type, NEW.content_mode, NEW.inline_bytes, NEW.resource_reference_bytes, NEW.producer_receipt_schema_name, NEW.producer_receipt_schema_version, NEW.producer_receipt_bytes, NEW.producer_receipt_sha256, NEW.created_at) IS DISTINCT FROM ROW(OLD.tenant_id, OLD.artifact_id, OLD.artifact_version, OLD.artifact_content_sha256, OLD.schema_name, OLD.schema_version, OLD.media_type, OLD.content_mode, OLD.inline_bytes, OLD.resource_reference_bytes, OLD.producer_receipt_schema_name, OLD.producer_receipt_schema_version, OLD.producer_receipt_bytes, OLD.producer_receipt_sha256, OLD.created_at) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF (NEW.row_version = OLD.row_version + 1) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    IF ((OLD.state = 'CREATED' AND NEW.state = 'VERIFIED' AND OLD.sealed_at IS NULL AND NEW.sealed_at IS NULL) OR (OLD.state = 'VERIFIED' AND NEW.state = 'SEALED' AND OLD.sealed_at IS NULL AND NEW.sealed_at IS NOT NULL)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
    END IF;
    RETURN NEW;
END;
$q002$;
ALTER FUNCTION "dayu_platform"."guard_q002_storage_v1"() OWNER TO "dayu_platform_function_owner";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q002_storage_v1"() FROM PUBLIC;
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q002_storage_v1"() FROM "dayu_platform_app";
REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q002_storage_v1"() FROM "dayu_platform_audit";
CREATE TRIGGER "tr_q002_storage_v1" BEFORE UPDATE OR DELETE ON "dayu_platform"."quant_artifacts" FOR EACH ROW EXECUTE FUNCTION "dayu_platform"."guard_q002_storage_v1"();
