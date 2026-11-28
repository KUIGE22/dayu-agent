# O16 R3 · 物理 ACL 精确清单

补充 R3 SHA-256 `9a0eb6e0015a974859d49508bd76ffcc8611eed75c162ed2c209b0adcaa5d289`，保留其 scope 和故障证明。
隔离 PostgreSQL 16.14 实物目录 `privilege-probe/physical-privileges.json` SHA-256 `2743886307a29ec45ccc66863e2b11ea5d053fac4ab9b35f3cfcc10f6eff1b86`。
探针执行全部余下 12 项原 SQL、编译当时两份新 SQL 后整体回滚。其 physical rows 证明当时没有下列业务可达授权。
本清单覆盖并收紧 R3 的提议项。系正常产品调用必需的持久 ACL，源冻结以后应按本清单与实际原生前后像严格等同。

| 实物关系 | 增加列 SELECT，固定给 `dayu_platform_function_owner` | 上锁用的列 UPDATE |
|---|---|---|
| `dayu_platform.quant_decision_batches` | `batch_cutoff_at, created_at, eligible_unit_count, execution_closed_at, execution_failure_code, execution_row_version, execution_state, expected_slot_count, expected_unit_count, ineligible_expected_proposal_line_count, ineligible_expected_treatment_count, ineligible_finalization_receipt_id, ineligible_finalization_receipt_sha256, ineligible_finalization_receipt_version, ineligible_finalization_row_version, ineligible_finalization_state, ineligible_finalized_at, ineligible_proposal_line_root_sha256, ineligible_treatment_root_sha256, ineligible_unit_count, input_row_version, sealed_at, slot_manifest_root_sha256, unit_manifest_root_sha256` | `input_row_version` 已有，不增授 |
| `dayu_platform.shadow_portfolios` | `arm_code, arm_id, base_currency, created_at, experiment_config_sha256, experiment_id, experiment_version, funding_artifact_content_sha256, funding_artifact_id, funding_artifact_state, funding_artifact_version, funding_schema_name, funding_schema_version, head_economic_commit_ordinal, head_economic_commit_sha256, head_economic_manifest_root_sha256, opening_artifact_content_sha256, opening_artifact_id, opening_artifact_state, opening_artifact_version, opening_manifest_sha256, opening_schema_name, opening_schema_version, portfolio_id, portfolio_sha256, portfolio_version, row_version, state, tenant_id` | `row_version` |
| `dayu_platform.shadow_cash_accounts` | `arm_code, arm_id, balance_minor, cash_account_id, created_at, created_candidate_id, created_decision_batch_id, created_decision_batch_sha256, created_decision_batch_version, created_effect_bundle_id, created_effect_bundle_sha256, created_effect_bundle_version, created_effect_kind, created_effect_ordinal, created_execution_window_id, created_security_id, created_unit_id, created_unit_sha256, created_unit_version, creation_origin, currency, experiment_config_sha256, experiment_id, experiment_version, last_candidate_id, last_decision_batch_id, last_decision_batch_sha256, last_decision_batch_version, last_effect_bundle_id, last_effect_bundle_sha256, last_effect_bundle_version, last_effect_kind, last_effect_ordinal, last_execution_window_id, last_security_id, last_unit_id, last_unit_sha256, last_unit_version, ledger_cursor, portfolio_id, portfolio_sha256, portfolio_version, projection_sha256, reserved_minor, row_version, tenant_id` | `row_version` |
| `dayu_platform.shadow_position_lots` | 全部 56 列已有，保持 | `row_version` |

精确 100 条原列 ACL 行变化。Q13 的 `input_row_version` 原 ACL 单项 `dayu_platform_function_owner=w/postgres`，
增加 SELECT 后为 `dayu_platform_function_owner=rw/postgres`。Q15 和 Q16 的 `row_version` 原 ACL 为 NULL，
增加 SELECT/UPDATE 后为 `dayu_platform_function_owner=rw/postgres`。Q17 的 `row_version` 原 ACL 单项
`dayu_platform_function_owner=r/postgres`，增加 UPDATE 后为 `dayu_platform_function_owner=rw/postgres`。
其他 96 处原列 ACL 均为 NULL，改为单项 `dayu_platform_function_owner=r/postgres`。
新加三条 `o16_opening_owner_lock_only_v1` policy，分别在 Q15、Q16、Q17。原命令 `w`、
restrictive、唯一原 function owner、USING `true`、WITH CHECK `false`，须实物验证。其他列及表级 ACL 原样保留。

Q10、Q11、Q12、Q14 的原 SELECT 已覆盖实际 full-row 或明确键，Q10/Q12 现有 UPDATE 已满足原锁。
Q18/Q19/Q20/Q21/Q43/Q44/Q45/Q46/Q47/Q73/Q74/Q75 与 execution effect, 本探针实物原所需读取已具备。
原 SQL 和原角色保持。任何未列权限的新增或另一种 ACL 前像，先以真实缺口证据另行审核。
