GRANT UPDATE (head_knowledge_commit_ordinal,head_knowledge_manifest_root_sha256,
                          head_knowledge_commit_sha256,row_version,updated_at)
                ON dayu_platform.settlement_knowledge_heads TO dayu_platform_function_owner;
            GRANT UPDATE (row_version) ON dayu_platform.shadow_settlement_obligations TO dayu_platform_function_owner;
            GRANT INSERT ON dayu_platform.settlement_knowledge_commits,dayu_platform.shadow_settlement_obligation_events
                TO dayu_platform_function_owner;
            GRANT UPDATE (event_sha256) ON dayu_platform.shadow_settlement_obligation_events TO dayu_platform_function_owner;
