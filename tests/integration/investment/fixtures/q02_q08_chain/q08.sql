GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_function_owner;

GRANT SELECT (tenant_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256, state)
    ON TABLE dayu_platform.quant_evidence_bundles TO dayu_platform_function_owner;
GRANT UPDATE (row_version)
    ON TABLE dayu_platform.quant_evidence_bundles TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform.guard_q008_parent_phase_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path TO pg_catalog, dayu_platform
SET row_security TO on
AS $guard$
DECLARE
    parent_state dayu_platform.quant_evidence_bundles.state%TYPE;
BEGIN
    SELECT parent.state INTO parent_state
    FROM dayu_platform.quant_evidence_bundles AS parent
    WHERE parent.tenant_id = NEW.tenant_id
      AND parent.evidence_bundle_id = NEW.evidence_bundle_id
      AND parent.evidence_bundle_version = NEW.evidence_bundle_version
      AND parent.evidence_bundle_sha256 = NEW.evidence_bundle_sha256
    FOR UPDATE OF parent;

    IF NOT FOUND OR parent_state IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
    END IF;
    RETURN NEW;
END;
$guard$;

ALTER FUNCTION dayu_platform.guard_q008_parent_phase_v1()
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.guard_q008_parent_phase_v1()
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;

CREATE TRIGGER tr_q008_parent_phase_v1
    BEFORE INSERT ON dayu_platform.quant_evidence_bundle_items
    FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q008_parent_phase_v1();

CREATE FUNCTION dayu_platform.guard_q008_storage_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path TO pg_catalog, dayu_platform
SET row_security TO on
AS $guard$
BEGIN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
END;
$guard$;

ALTER FUNCTION dayu_platform.guard_q008_storage_v1()
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.guard_q008_storage_v1()
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;

CREATE TRIGGER tr_q008_storage_v1
    BEFORE UPDATE OR DELETE ON dayu_platform.quant_evidence_bundle_items
    FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q008_storage_v1();
