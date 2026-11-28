GRANT SELECT (state, tenant_id, experiment_id, experiment_version, experiment_config_sha256,
    horizon_id, evaluation_version, cost_cutoff_at, cost_set_id, cost_set_version,
    cost_knowledge_cut_id, cost_knowledge_cut_version, cost_knowledge_commit_ordinal,
    cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256, cost_knowledge_cut_sha256,
    cost_allocation_policy_version, cost_allocation_policy_sha256, cost_recipient_manifest_sha256,
    shared_pool_recipient_id, shared_pool_recipient_sha256, cost_base_currency)
    ON TABLE dayu_platform.model_cost_sets TO dayu_platform_function_owner;
GRANT UPDATE (row_version)
    ON TABLE dayu_platform.model_cost_sets TO dayu_platform_function_owner;
