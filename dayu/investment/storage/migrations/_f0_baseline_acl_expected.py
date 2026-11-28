"""原 Main 0008 平台表的 app 表级和列级授权预期。"""

# 冻结 0001–0008 的全部 34 张表均授予 app SELECT、INSERT，audit SELECT。
# 仅 0001 增加以下表级权限。每条授权均由表 owner 发出，无转授权限。
_APP_TABLE_EXTRAS: dict[str, tuple[str, ...]] = {
    "api_tokens": ("UPDATE",),
    "companies": ("UPDATE",),
    "organizations": ("UPDATE",),
    "permissions": ("UPDATE",),
    "role_permissions": ("DELETE",),
    "roles": ("UPDATE",),
    "securities": ("UPDATE",),
    "source_definitions": ("UPDATE",),
    "source_subscriptions": ("UPDATE",),
    "user_roles": ("DELETE",),
    "users": ("UPDATE",),
}

# 0003、0004、0005、0007 独立声明的列级 UPDATE，逐表保留源授权列顺序。
_APP_UPDATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "agent_run_correlations": ("state", "observed_at", "last_observation_sha256", "updated_at", "version"),
    "claim_conflicts": (
        "status", "version", "updated_at", "resolution_operation_id", "resolution_operation_fingerprint",
        "resolution_new_version_id", "resolution_new_link_id", "resolution_reviewer_user_id",
        "resolution_reviewer_token_id", "resolution_user_role_id", "resolution_role_permission_id",
        "resolution_permission_id", "resolution_permission_key", "resolution_checked_at", "resolution_policy",
        "resolution_reason", "resolved_at",
    ),
    "claims": ("version", "updated_at"),
    "job_attempts": (
        "state", "lease_expires_at", "last_heartbeat_at", "finished_at", "safe_failure_code", "updated_at", "version",
    ),
    "job_definitions": ("status", "updated_at", "version"),
    "job_leases": ("released_at", "release_reason", "updated_at", "version"),
    "job_runs": (
        "state", "available_at", "current_attempt_number", "next_event_sequence", "cancel_requested_at",
        "cancel_reason", "completed_at", "safe_failure_code", "updated_at", "version",
    ),
    "job_schedule_occurrences": ("state", "job_run_id", "skip_reason", "updated_at"),
    "job_schedules": ("state", "next_fire_at", "version", "updated_at"),
    "research_candidates": ("state", "version", "updated_at", "rejection_code"),
    "source_health_states": (
        "status", "consecutive_failures", "safe_error_code", "version", "observed_at", "last_source_sync_run_id",
        "updated_at",
    ),
    "source_sync_operations": (
        "owner_attempt_id", "generation", "acquired_at", "owner_binding_disposition", "state",
        "terminal_source_sync_run_id", "updated_at",
    ),
}
