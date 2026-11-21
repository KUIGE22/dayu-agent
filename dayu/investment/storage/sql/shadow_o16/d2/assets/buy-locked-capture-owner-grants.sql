GRANT SELECT ON dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,
                dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations,
                dayu_platform.execution_effect_bundles,dayu_platform.shadow_projection_receipts TO dayu_platform_function_owner;
            GRANT UPDATE (row_version) ON dayu_platform.unit_arm_continuation_checkpoints,
                dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,
                dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
            GRANT INSERT ON dayu_platform.shadow_projection_receipts TO dayu_platform_function_owner;
            GRANT UPDATE (projection_receipt_sha256) ON dayu_platform.shadow_projection_receipts TO dayu_platform_function_owner;
            GRANT SELECT ON dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings
                TO dayu_platform_function_owner;
