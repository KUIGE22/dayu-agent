"""原 0008 函数正文与显式触发器的冻结期望。"""

# 源码固定于 2ef42916d3560ac69a4f4c28d3480e3dec407021 的 0003–0008 迁移。
# 函数正文按 DDL 中两个美元引号之间的原始 UTF-8 字节取 SHA-256。
_EXPECTED_ROUTINES: tuple[tuple[str, str, str, str, str, bool, str, str], ...] = (
    (
        "evidence_decimal_valid", "numeric", "sql",
        "fcfd029e68f4c8dd21652a783728a7a2a6b1b1ef24c2893f1b4090c60ea36a6d",
        "boolean", True, "i", "s",
    ),
    (
        "evidence_link_digest_insert", "", "plpgsql",
        "ccbb0b2fcedbd035b70a8847b9a12b3af179ab7842aaabba3a94db32cbcafe0b",
        "trigger", False, "v", "u",
    ),
    (
        "evidence_locator_valid", "jsonb", "sql",
        "adf7b2a9f7ffd4878e455d9659d73f8becc45a140bc6bd8776fa47e5e91f089b",
        "boolean", True, "i", "s",
    ),
    (
        "guard_agent_run_correlations_immutable_columns", "", "plpgsql",
        "c7c0389a3bab4218f087242fdfc1ddcf724cc5c784a369cda7b2fb2dd046129c",
        "trigger", False, "v", "u",
    ),
    (
        "guard_evidence_append_only", "", "plpgsql",
        "154bd2f3896ec0c1fcc8962acc9bbf5bcece90beab55d2a226b26b3c4f29a8a5",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_attempts_immutable_columns", "", "plpgsql",
        "c19b3b3c1ff663e901e7d8187c58295a1e8f07461adf76eebf302fb2c3ffbc1c",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_definitions_immutable_columns", "", "plpgsql",
        "5bb68a88eb1368d42045a63208da05dacb3286746b5390e537b14a5427d4cd16",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_leases_immutable_columns", "", "plpgsql",
        "78574626ea5c99edbf718fc9da56715f0b7135a036d3fac49440fecab3ab8fc4",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_runs_immutable_columns", "", "plpgsql",
        "1401f061dba33d9dcba111b75bbdac63666f21f1eafc234dab6dce563a7e8550",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_runs_request_identity_immutable", "", "plpgsql",
        "86ca155130f02f237d8b684cd2814a79ae691b940e7b394d824e925264cf09a5",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_schedule_occurrences_immutable_columns", "", "plpgsql",
        "f5c8991f74f3310535e737bc9e11f6fe735c2f8b970fbc4425425cb48272af56",
        "trigger", False, "v", "u",
    ),
    (
        "guard_job_schedules_immutable_columns", "", "plpgsql",
        "7c6961d241e985305e0d46b38a14e984a0851cf86bd9c7fe766ea6095bdef227",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_health_alert_outbox_append_only", "", "plpgsql",
        "a9d1bb0504f77674f168a9a6fc85f386b95bdf0cad355a3c716a84afd3e307aa",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_health_snapshots_append_only", "", "plpgsql",
        "f9372d935972c8a3b49e31f6636adbfb53f24610082877b14b64da596d673080",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_health_states_delete", "", "plpgsql",
        "9d3879d187eee486e0e2fdfabaa0ae7fb3c86fa230fbbe0d0de28f039848320c",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_health_states_transition", "", "plpgsql",
        "8785bbe1e062a09cb53b525d2887362ed55cba1812dc62179ec06185cc60a198",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_sync_operations_delete", "", "plpgsql",
        "6d26de484ee0efc1af7350f926f6b93447f51559e09dd4f4d4d2586b984250fe",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_sync_operations_transition", "", "plpgsql",
        "9e0517b80147ab92de27a7407eccb25104ee7df3a9076fefb988774785b197d1",
        "trigger", False, "v", "u",
    ),
    (
        "guard_source_sync_runs_append_only", "", "plpgsql",
        "249004ac9f3654d101308349e84d84f3f375ae266469b89a66752de0ca072dc7",
        "trigger", False, "v", "u",
    ),
    (
        "job_leases_single_release", "", "plpgsql",
        "7752ed7ab4c81c86e5a89471545702f61456961e72763ee00fd2975b60c91a45",
        "trigger", False, "v", "u",
    ),
    (
        "source_health_snapshots_require_v2_insert", "", "plpgsql",
        "a94c794978a5881eee70d0b409898cc73b1814ae1721d68c12432e93777fa8b3",
        "trigger", False, "v", "u",
    ),
    (
        "source_health_states_require_initial_insert", "", "plpgsql",
        "b3373a1d7efe145918ff92be305cc49076885ed88d46d0cbfd5b5de8fb46b936",
        "trigger", False, "v", "u",
    ),
    (
        "source_sync_operations_require_initial_insert", "", "plpgsql",
        "1433bd28945d28e21f9cbacf14a1300e3aca1680daf1d00e4ffb119ee92b7a9e",
        "trigger", False, "v", "u",
    ),
    (
        "source_sync_runs_require_v1_insert", "", "plpgsql",
        "6b7f21d892e33681e79a6a757da38e11cadc5fc68b8410bf1323b30907d6b881",
        "trigger", False, "v", "u",
    ),
)

_EXPECTED_TRIGGERS: tuple[tuple[str, str, str, int], ...] = (
    (
        "agent_run_correlations", "guard_agent_run_correlations_immutable_columns_trigger",
        "guard_agent_run_correlations_immutable_columns", 19,
    ),
    (
        "candidate_intake_receipts", "candidate_intake_receipts_append_only_trigger",
        "guard_evidence_append_only", 27,
    ),
    ("claim_versions", "claim_versions_append_only_trigger", "guard_evidence_append_only", 27),
    ("evidence_links", "evidence_links_append_only_trigger", "guard_evidence_append_only", 27),
    ("evidence_links", "evidence_links_digest_insert_trigger", "evidence_link_digest_insert", 7),
    ("facts", "facts_append_only_trigger", "guard_evidence_append_only", 27),
    (
        "job_attempts", "guard_job_attempts_immutable_columns_trigger",
        "guard_job_attempts_immutable_columns", 19,
    ),
    (
        "job_definitions", "guard_job_definitions_immutable_columns_trigger",
        "guard_job_definitions_immutable_columns", 19,
    ),
    ("job_leases", "guard_job_leases_immutable_columns_trigger", "guard_job_leases_immutable_columns", 19),
    ("job_leases", "job_leases_single_release_trigger", "job_leases_single_release", 19),
    ("job_runs", "guard_job_runs_immutable_columns_trigger", "guard_job_runs_immutable_columns", 19),
    (
        "job_runs", "guard_job_runs_request_identity_immutable_trigger",
        "guard_job_runs_request_identity_immutable", 19,
    ),
    (
        "job_schedule_occurrences", "guard_job_schedule_occurrences_immutable_columns_trigger",
        "guard_job_schedule_occurrences_immutable_columns", 19,
    ),
    (
        "job_schedules", "guard_job_schedules_immutable_columns_trigger",
        "guard_job_schedules_immutable_columns", 19,
    ),
    (
        "source_health_alert_outbox", "guard_source_health_alert_outbox_append_only_trigger",
        "guard_source_health_alert_outbox_append_only", 27,
    ),
    (
        "source_health_snapshots", "guard_source_health_snapshots_append_only_trigger",
        "guard_source_health_snapshots_append_only", 27,
    ),
    (
        "source_health_snapshots", "source_health_snapshots_require_v2_insert_trigger",
        "source_health_snapshots_require_v2_insert", 7,
    ),
    (
        "source_health_states", "guard_source_health_states_delete_trigger",
        "guard_source_health_states_delete", 11,
    ),
    (
        "source_health_states", "guard_source_health_states_transition_trigger",
        "guard_source_health_states_transition", 19,
    ),
    (
        "source_health_states", "source_health_states_require_initial_insert_trigger",
        "source_health_states_require_initial_insert", 7,
    ),
    (
        "source_sync_operations", "guard_source_sync_operations_delete_trigger",
        "guard_source_sync_operations_delete", 11,
    ),
    (
        "source_sync_operations", "guard_source_sync_operations_transition_trigger",
        "guard_source_sync_operations_transition", 19,
    ),
    (
        "source_sync_operations", "source_sync_operations_require_initial_insert_trigger",
        "source_sync_operations_require_initial_insert", 7,
    ),
    (
        "source_sync_runs", "guard_source_sync_runs_append_only_trigger",
        "guard_source_sync_runs_append_only", 27,
    ),
    (
        "source_sync_runs", "source_sync_runs_require_v1_insert_trigger",
        "source_sync_runs_require_v1_insert", 7,
    ),
)
