CREATE FUNCTION dayu_platform.guard_q071_parent_phase_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path TO pg_catalog, dayu_platform
SET row_security TO on
AS $guard$
DECLARE
    locked_parent record;
BEGIN
    SELECT parent.state,
           parent.tenant_id, parent.experiment_id, parent.experiment_version,
           parent.experiment_config_sha256, parent.horizon_id, parent.evaluation_version,
           parent.cost_cutoff_at, parent.cost_set_id, parent.cost_set_version,
           parent.cost_knowledge_cut_id, parent.cost_knowledge_cut_version,
           parent.cost_knowledge_commit_ordinal, parent.cost_knowledge_manifest_root_sha256,
           parent.cost_knowledge_commit_sha256, parent.cost_knowledge_cut_sha256,
           parent.cost_allocation_policy_version, parent.cost_allocation_policy_sha256,
           parent.cost_recipient_manifest_sha256, parent.shared_pool_recipient_id,
           parent.shared_pool_recipient_sha256, parent.cost_base_currency
      INTO locked_parent
    FROM dayu_platform.model_cost_sets AS parent
    WHERE parent.tenant_id = NEW.tenant_id
      AND parent.cost_set_id = NEW.cost_set_id
      AND parent.cost_set_version = NEW.cost_set_version
    FOR UPDATE OF parent;

    IF NOT FOUND OR locked_parent.state IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
    END IF;

    IF ROW(NEW.tenant_id, NEW.experiment_id, NEW.experiment_version,
           NEW.experiment_config_sha256, NEW.horizon_id, NEW.evaluation_version,
           NEW.cost_cutoff_at, NEW.cost_set_id, NEW.cost_set_version,
           NEW.cost_knowledge_cut_id, NEW.cost_knowledge_cut_version,
           NEW.cut_cost_knowledge_commit_ordinal, NEW.cut_cost_knowledge_manifest_root_sha256,
           NEW.cut_cost_knowledge_commit_sha256, NEW.cost_knowledge_cut_sha256,
           NEW.cost_allocation_policy_version, NEW.cost_allocation_policy_sha256,
           NEW.cost_recipient_manifest_sha256, NEW.shared_pool_recipient_id,
           NEW.shared_pool_recipient_sha256, NEW.cost_base_currency)
       IS DISTINCT FROM
       ROW(locked_parent.tenant_id, locked_parent.experiment_id, locked_parent.experiment_version,
           locked_parent.experiment_config_sha256, locked_parent.horizon_id, locked_parent.evaluation_version,
           locked_parent.cost_cutoff_at, locked_parent.cost_set_id, locked_parent.cost_set_version,
           locked_parent.cost_knowledge_cut_id, locked_parent.cost_knowledge_cut_version,
           locked_parent.cost_knowledge_commit_ordinal, locked_parent.cost_knowledge_manifest_root_sha256,
           locked_parent.cost_knowledge_commit_sha256, locked_parent.cost_knowledge_cut_sha256,
           locked_parent.cost_allocation_policy_version, locked_parent.cost_allocation_policy_sha256,
           locked_parent.cost_recipient_manifest_sha256, locked_parent.shared_pool_recipient_id,
           locked_parent.shared_pool_recipient_sha256, locked_parent.cost_base_currency) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_PARENT_PHASE_INVALID';
    END IF;
    RETURN NEW;
END;
$guard$;

ALTER FUNCTION dayu_platform.guard_q071_parent_phase_v1()
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.guard_q071_parent_phase_v1()
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;

CREATE TRIGGER tr_q071_parent_phase_v1
    BEFORE INSERT ON dayu_platform.model_cost_set_entries
    FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q071_parent_phase_v1();

CREATE FUNCTION dayu_platform.guard_q071_storage_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path TO pg_catalog, dayu_platform
SET row_security TO on
AS $guard$
BEGIN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
END;
$guard$;

ALTER FUNCTION dayu_platform.guard_q071_storage_v1()
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.guard_q071_storage_v1()
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;

CREATE TRIGGER tr_q071_storage_v1
    BEFORE UPDATE OR DELETE ON dayu_platform.model_cost_set_entries
    FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q071_storage_v1();
