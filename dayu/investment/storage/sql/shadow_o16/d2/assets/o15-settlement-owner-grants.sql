GRANT UPDATE (enqueue_state,continuation_job_run_id,job_request_receipt_id,job_request_receipt_version,
                job_request_receipt_sha256,continuation_sha256,economic_state,closed_at,
    last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256
)
                ON dayu_platform.shadow_settlement_obligations TO dayu_platform_function_owner;
            GRANT UPDATE (settled_quantity,projection_sha256,
    last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256
)
                ON dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
