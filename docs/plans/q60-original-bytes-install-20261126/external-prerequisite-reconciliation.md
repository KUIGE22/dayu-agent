# Q60 用户侧 23 项外部前置逐项对账

本表回答一件事：这 23 项到底卡在什么上，其中哪些现在就能解开。结论先说：

- 23 项不是 23 个外部系统，而是 23 个 SQL 对象（4 个触发器、19 个函数）。
- 它们共同引用 31 个不同的前置对象；其中 23 个在仓库内已有同名 `CREATE FUNCTION` 定义。
- 其余 8 个里，1 个是 `uuid_generate_v5`，由 `uuid-ossp` 扩展提供，扩展交付包已取证（见 `extension-delivery-receipt.md`）。
- 剩下 7 个经逐一核查，全部能在本机定位到生产者或权威原字节，其中 2 个是表而不是函数。没有一项需要新写实现，也不存在「由外部交付方提供」的未知件。
- 「无本地定义」是扫描口径造成的假象：`ext_defined.json` 只匹配 `docs/plans/**/*.sql` 里的 `CREATE FUNCTION <名称>`，于是 `CREATE TABLE`、函数改名、`pg_proc` 克隆、归档原字节四类生产者全部落成「无定义」。
- 但「能定位到原字节」不等于「已在策略中装配」。按 Q60 策略实际输入核查：2 个对象由 DO 块在运行期派生（静态扫描器不认 DO 创造者），3 个位于策略只安装了部分字节段的归档文件之外，2 个的 DDL 文件根本不在策略输入内。详见下一节。

## 7 个对象的真实来源

| 对象 | 种类 | 一手证据 |
| --- | --- | --- |
| `dayu_o08_policy_source.seal_receipts_v1` | 表 | `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql:2` `CREATE TABLE`；同文件含 RLS + FORCE RLS、策略 `staged_o08_seal_owner_v1`、`GRANT SELECT,INSERT` 给 `dayu_platform_function_owner`、两个 ALWAYS 触发器 |
| `dayu_shadow_execution.settlement_delegation_receipts_v1` | 表 | `docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql:2` `CREATE TABLE`；消费方以 `%ROWTYPE`、`to_regclass`、`SELECT ... INTO STRICT` 引用行类型 |
| `dayu_shadow_execution._plan_locked_buy_owner_admission_v1` | 函数，由改名产生 | 原名 `_plan_locked_buy_admission_v1` 有 `CREATE FUNCTION`（`buy-admission-intent.sql:3`）；改名映射见 `buy-admission-owner-plan.sql:48`；签名与摘要 pin 见 `buy-admission-deployment-pin.sql:143` |
| `dayu_platform._read_brief_scalar_threshold_observations_v2` | 函数，由 pg_proc 克隆产生 | `utils/q60_unparsed_control.py:72` 记 `a108:s0001` 为 `pg_proc_clone: _read_brief_threshold_observations_v1 -> _read_brief_scalar_threshold_observations_v2`；`p09-brief-composed-thresholds.sql:45-48` 对该签名做 `ALTER ... OWNER` 与 `REVOKE ALL` |
| `dayu_platform.knowledge_cost_content_preimage_v1` | 函数，归档原字节 | `workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:501`；归档文件 sha256 `a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171`，与 `test_b0_native_cost_population.py` 的 `_KNOWLEDGE_SHA` 一致 |
| `dayu_platform.guard_settlement_knowledge_exact_one_v1()` | 函数，归档原字节 | `workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:1043`；另有独立文件 `workspace/tmp/full88-knowledge-real-SQL-concentrated-fix-20261024/guard_settlement_knowledge_exact_one_v1.sql`，sha256 `c3e91b9a58f0d696b180adcbe2cd69ca3f503e209db2ff26564c489f222a83b6`，与 `o15_deadline_commit_install.py` 的 `_KNOWLEDGE_GUARD_PIN` 一致 |
| `dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()` | 函数，归档原字节 | `workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:1406`；实测函数体 sha256 `4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1`，与 `staged-o32-cost-guards.sql:29`、`:32` 断言的 `body_sha` 逐字节相同 |
## 7 个对象在 Q60 策略中的装配状态

「本机能找到原字节」与「Q60 安装时会创建它」是两回事。下表按策略实际输入核查（`docs/plans/q60-formal-20261125/creation-policy-v2.json` 的 6889 个 step 与其引用的 137 个 SQL 文件）：

| 对象 | 策略装配状态 | 后果 |
| --- | --- | --- |
| `dayu_o08_policy_source.seal_receipts_v1` | **策略未装配**：`staged-o08-policy-seal.sql` 不被任何 Q60 策略 JSON 引用，也不在任何安装 step 中（`creation-policy-v2.json` 6889 步内零命中） | 消费方 `_validate_p09_precedence_review_v9` 在正式安装后仍会找不到该表 |
| `dayu_shadow_execution.settlement_delegation_receipts_v1` | **策略未装配**：`staged-o15-settlement-delegation.sql` 不被任何 Q60 策略 JSON 引用，也不在任何安装 step 中 | 消费方 `_observe_brief_pending_checkpoint_v1` 在正式安装后仍会找不到该表 |
| `dayu_shadow_execution._plan_locked_buy_owner_admission_v1` | **策略运行期派生**：`buy-admission-owner-plan.sql` 在 `creation-policy-v2.json` 的 step 3522，由文件首部 DO 块从 `_plan_locked_buy_admission_v1` 派生；静态扫描器不认 DO 创造者，故 `candidates` 为空 | 运行期由 DO 块创建；需补运行期证据，不能只靠静态图 |
| `dayu_platform._read_brief_scalar_threshold_observations_v2` | **策略运行期派生**：`p09-brief-composed-thresholds.sql` 在 step 4185–4187，由 DO 块内 `EXECUTE replace(...)` 克隆产生；静态扫描器不认 DO 创造者 | 运行期由 DO 块克隆；需补运行期证据，不能只靠静态图 |
| `dayu_platform.knowledge_cost_content_preimage_v1` | **策略切片外**：该文件是策略输入，但只安装字节段 `[74931, 80792)`（第 894–965 行）；本函数位于字节 38847（第 501 行），不在安装切片内 | a082 的正式安装缺该函数，须扩展 `knowledge-functions.sql` 的安装切片 |
| `dayu_platform.guard_settlement_knowledge_exact_one_v1()` | **策略切片外**：本函数位于字节 89182（第 1043 行），不在已安装的 `[74931, 80792)` 内 | a013 的两个触发器无守卫函数，须扩展安装切片 |
| `dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()` | **策略切片外**：本函数位于字节 146808（第 1406 行），不在已安装的 `[74931, 80792)` 内 | a013 的两个触发器无守卫函数，须扩展安装切片 |

所以 `body-order-*.json` 里这 7 项的 `candidates: []` 与 `no_native_creator_external_or_DO_evidence_required` 是**真实结论**，不是扫描假象：策略确实没有以静态 `CREATE` 形式安装它们。
修法分三类：DO 派生项要补运行期证据（扫描器已声明不认 DO 创造者）；切片外项要把对应字节段加进策略；未装配项要把 DDL 文件纳为策略资产并加入安装序列。

## 逐项清单

| ID | 目标对象 | 前置对象数 | 其中未直接匹配 `CREATE FUNCTION` |
| --- | --- | ---: | ---: |
| [a013:s0001](signing-a013-s0001.json) | `trigger:dayu_platform.shadow_settlement_obligation_events.ct_settlement_knowledge_exact_one` | 1 | 1 |
| [a013:s0002](signing-a013-s0002.json) | `trigger:dayu_platform.settlement_knowledge_commits.ct_settlement_knowledge_exact_one` | 1 | 1 |
| [a013:s0005](signing-a013-s0005.json) | `trigger:dayu_platform.model_invocation_cost_resolutions.ct_cost_resolution_knowledge_exact_one` | 1 | 1 |
| [a013:s0006](signing-a013-s0006.json) | `trigger:dayu_platform.cost_resolution_knowledge_commits.ct_cost_resolution_knowledge_exact_one` | 1 | 1 |
| [a027:s0001](signing-a027-s0001.json) | `function:dayu_platform._outcome_label_expected_v1(dayu_platform.common_outcome_snapshots,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | 1 | 0 |
| [a029:s0001](signing-a029-s0001.json) | `function:dayu_platform._observe_brief_pending_checkpoint_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,pg_catalog.uuid)` | 2 | 1 |
| [a037:s0001](signing-a037-s0001.json) | `function:dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)` | 1 | 0 |
| [a040:s0001](signing-a040-s0001.json) | `function:dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)` | 1 | 1 |
| [a049:s0008](signing-a049-s0008.json) | `function:dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)` | 1 | 0 |
| [a075:s0019](signing-a075-s0019.json) | `function:dayu_platform.finalize_common_outcome_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | 8 | 0 |
| [a076:s0014](signing-a076-s0014.json) | `function:dayu_platform._held_valuation_ledger_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.common_outcome_snapshots,pg_catalog.bpchar)` | 2 | 0 |
| [a080:s0001](signing-a080-s0001.json) | `function:dayu_platform._outcome_reject_veto_source_v1(dayu_platform.common_outcome_snapshots,dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings)` | 2 | 0 |
| [a082:s0001](signing-a082-s0001.json) | `function:dayu_platform._read_brief_billing_items_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | 1 | 1 |
| [a084:s0001](signing-a084-s0001.json) | `function:dayu_platform._verify_brief_terminal_observation_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)` | 2 | 0 |
| [a100:s0005](signing-a100-s0005.json) | `function:dayu_platform._ineligible_checkpoint_expected_v1(dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,dayu_platform.trade_proposal_lines,pg_catalog.timestamptz)` | 1 | 0 |
| [a101:s0003](signing-a101-s0003.json) | `function:dayu_platform._staged_o26_proposal_expected_v1(dayu_platform.quant_decision_batches,pg_catalog.text,pg_catalog.timestamptz,pg_catalog.bool)` | 2 | 0 |
| [a101:s0007](signing-a101-s0007.json) | `function:dayu_platform._ineligible_batch_finalization_expected_v1(dayu_platform.quant_decision_batches)` | 1 | 0 |
| [a101:s0009](signing-a101-s0009.json) | `function:dayu_platform._check_ineligible_proposal_manifest_v1()` | 2 | 0 |
| [a109:s0002](signing-a109-s0002.json) | `function:dayu_platform._read_p09_brief_precedence_evidence_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | 1 | 1 |
| [a110:s0010](signing-a110-s0010.json) | `function:dayu_platform._validate_p09_precedence_review_v9()` | 3 | 1 |
| [a115:s0001](signing-a115-s0001.json) | `function:dayu_platform._assert_p09_terminal_history_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)` | 2 | 0 |
| [a118:s0001](signing-a118-s0001.json) | `function:dayu_platform._held_portfolio_fill_population_v1(dayu_platform.common_outcome_ledger_cuts,pg_catalog.timestamptz)` | 2 | 0 |
| [a132:s0029](signing-a132-s0029.json) | `function:dayu_platform.append_staged_ledger_safety_incident_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | 1 | 0 |

## 逐项明细

### a013:s0001

目标：`trigger:dayu_platform.shadow_settlement_obligation_events.ct_settlement_knowledge_exact_one`

- `dayu_platform.guard_settlement_knowledge_exact_one_v1()` — 未直接匹配；函数，归档原字节，见上文来源表

### a013:s0002

目标：`trigger:dayu_platform.settlement_knowledge_commits.ct_settlement_knowledge_exact_one`

- `dayu_platform.guard_settlement_knowledge_exact_one_v1()` — 未直接匹配；函数，归档原字节，见上文来源表

### a013:s0005

目标：`trigger:dayu_platform.model_invocation_cost_resolutions.ct_cost_resolution_knowledge_exact_one`

- `dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()` — 未直接匹配；函数，归档原字节，见上文来源表

### a013:s0006

目标：`trigger:dayu_platform.cost_resolution_knowledge_commits.ct_cost_resolution_knowledge_exact_one`

- `dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()` — 未直接匹配；函数，归档原字节，见上文来源表

### a027:s0001

目标：`function:dayu_platform._outcome_label_expected_v1(dayu_platform.common_outcome_snapshots,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)`

- `dayu_platform._verify_common_forward_present_v1` — 有本地 `CREATE FUNCTION`

### a029:s0001

目标：`function:dayu_platform._observe_brief_pending_checkpoint_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,pg_catalog.uuid)`

- `dayu_shadow_execution._settled_observation_hash_v1` — 有本地 `CREATE FUNCTION`
- `dayu_shadow_execution.settlement_delegation_receipts_v1` — 未直接匹配；表，见上文来源表

### a037:s0001

目标：`function:dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)`

- `dayu_shadow_execution._materialize_buy_owner_checkpoint_v1` — 有本地 `CREATE FUNCTION`

### a040:s0001

目标：`function:dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)`

- `dayu_shadow_execution._plan_locked_buy_owner_admission_v1` — 未直接匹配；函数，由改名产生，见上文来源表

### a049:s0008

目标：`function:dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)`

- `dayu_shadow_execution._materialize_buy_owner_checkpoint_v1` — 有本地 `CREATE FUNCTION`

### a075:s0019

目标：`function:dayu_platform.finalize_common_outcome_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)`

- `dayu_platform._unit_deadline_failure_expected_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_deadline_failure_expected_v1(dayu_platform.common_outcome_snapshots,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_deadline_failure_hash_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_missing_outcome_expected_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_missing_outcome_hash_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_realized_outcome_expected_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._unit_realized_outcome_hash_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._verify_common_forward_present_v1` — 有本地 `CREATE FUNCTION`

### a076:s0014

目标：`function:dayu_platform._held_valuation_ledger_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.common_outcome_snapshots,pg_catalog.bpchar)`

- `dayu_shadow_execution._verify_sell_fill_t0_ledger_v1` — 有本地 `CREATE FUNCTION`
- `dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)` — 有本地 `CREATE FUNCTION`

### a080:s0001

目标：`function:dayu_platform._outcome_reject_veto_source_v1(dayu_platform.common_outcome_snapshots,dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings)`

- `dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1` — 有本地 `CREATE FUNCTION`
- `dayu_shadow_execution._read_peer_no_effect_source_v1` — 有本地 `CREATE FUNCTION`

### a082:s0001

目标：`function:dayu_platform._read_brief_billing_items_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)`

- `dayu_platform.knowledge_cost_content_preimage_v1` — 未直接匹配；函数，归档原字节，见上文来源表

### a084:s0001

目标：`function:dayu_platform._verify_brief_terminal_observation_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)`

- `dayu_shadow_execution._peer_no_effect_child_manifest_v1` — 有本地 `CREATE FUNCTION`
- `dayu_shadow_execution._settled_observation_hash_v1` — 有本地 `CREATE FUNCTION`

### a100:s0005

目标：`function:dayu_platform._ineligible_checkpoint_expected_v1(dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,dayu_platform.trade_proposal_lines,pg_catalog.timestamptz)`

- `dayu_ineligible_identity.uuid_generate_v5` — 由 `uuid-ossp` 扩展提供

### a101:s0003

目标：`function:dayu_platform._staged_o26_proposal_expected_v1(dayu_platform.quant_decision_batches,pg_catalog.text,pg_catalog.timestamptz,pg_catalog.bool)`

- `dayu_platform._project_staged_o29_treatment_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._read_staged_o29_assessment_v1` — 有本地 `CREATE FUNCTION`

### a101:s0007

目标：`function:dayu_platform._ineligible_batch_finalization_expected_v1(dayu_platform.quant_decision_batches)`

- `dayu_platform._staged_o26_finalize_expected_v1` — 有本地 `CREATE FUNCTION`

### a101:s0009

目标：`function:dayu_platform._check_ineligible_proposal_manifest_v1()`

- `dayu_platform._assert_staged_o26_prefix_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._staged_o26_finalize_expected_v1` — 有本地 `CREATE FUNCTION`

### a109:s0002

目标：`function:dayu_platform._read_p09_brief_precedence_evidence_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)`

- `dayu_platform._read_brief_scalar_threshold_observations_v2` — 未直接匹配；函数，由 pg_proc 克隆产生，见上文来源表

### a110:s0010

目标：`function:dayu_platform._validate_p09_precedence_review_v9()`

- `dayu_o08_policy_source.seal_receipts_v1` — 未直接匹配；表，见上文来源表
- `dayu_platform._validate_mixed_o08_brief_policy_v1` — 有本地 `CREATE FUNCTION`
- `dayu_platform._validate_mixed_o08_brief_policy_v1(dayu_platform.quant_policy_snapshots)` — 有本地 `CREATE FUNCTION`

### a115:s0001

目标：`function:dayu_platform._assert_p09_terminal_history_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)`

- `dayu_platform._read_o15_p09_terminal_clock_v2` — 有本地 `CREATE FUNCTION`
- `dayu_platform._read_o15_p09_terminal_clock_v2(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)` — 有本地 `CREATE FUNCTION`

### a118:s0001

目标：`function:dayu_platform._held_portfolio_fill_population_v1(dayu_platform.common_outcome_ledger_cuts,pg_catalog.timestamptz)`

- `dayu_shadow_execution._verify_sell_fill_t0_ledger_v1` — 有本地 `CREATE FUNCTION`
- `dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)` — 有本地 `CREATE FUNCTION`

### a132:s0029

目标：`function:dayu_platform.append_staged_ledger_safety_incident_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)`

- `dayu_ineligible_identity.uuid_generate_v5` — 由 `uuid-ossp` 扩展提供

## 逐个对象的来源与待测项

本表只列两件事：本机已核实的来源，以及仍只能在目标库实测的三列。
owner、raw/effective ACL、OID 与目录行推不出来，也不允许用同类对象的惯例代替实测值填入。

| 对象 | 消费绑定 | 本机来源（已核验） | owner（实测） | raw/effective ACL（实测） | 目标环境 OID/目录行 |
| --- | --- | --- | --- | --- | --- |
| `dayu_o08_policy_source.seal_receipts_v1` | [a110:s0010](signing-a110-s0010.json) | 表：`docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql:2` `CREATE TABLE`；同文件含 RLS + FORCE RLS、策略 `staged_o08_seal_owner_v1`、`GRANT SELECT,INSERT` 给 `dayu_platform_function_owner`、两个 ALWAYS 触发器 | | | |
| `dayu_shadow_execution.settlement_delegation_receipts_v1` | [a029:s0001](signing-a029-s0001.json) | 表：`docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql:2` `CREATE TABLE`；消费方以 `%ROWTYPE`、`to_regclass`、`SELECT ... INTO STRICT` 引用行类型 | | | |
| `dayu_shadow_execution._plan_locked_buy_owner_admission_v1` | [a040:s0001](signing-a040-s0001.json) | 函数，由改名产生：原名 `_plan_locked_buy_admission_v1` 有 `CREATE FUNCTION`（`buy-admission-intent.sql:3`）；改名映射见 `buy-admission-owner-plan.sql:48`；签名与摘要 pin 见 `buy-admission-deployment-pin.sql:143` | | | |
| `dayu_platform._read_brief_scalar_threshold_observations_v2` | [a109:s0002](signing-a109-s0002.json) | 函数，由 pg_proc 克隆产生：`utils/q60_unparsed_control.py:72` 记 `a108:s0001` 为 `pg_proc_clone: _read_brief_threshold_observations_v1 -> _read_brief_scalar_threshold_observations_v2`；`p09-brief-composed-thresholds.sql:45-48` 对该签名做 `ALTER ... OWNER` 与 `REVOKE ALL` | | | |
| `dayu_platform.knowledge_cost_content_preimage_v1` | [a082:s0001](signing-a082-s0001.json) | 函数，归档原字节：`workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:501`；归档文件 sha256 `a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171`，与 `test_b0_native_cost_population.py` 的 `_KNOWLEDGE_SHA` 一致 | | | |
| `dayu_platform.guard_settlement_knowledge_exact_one_v1()` | [a013:s0001](signing-a013-s0001.json)、[a013:s0002](signing-a013-s0002.json) | 函数，归档原字节：`workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:1043`；另有独立文件 `workspace/tmp/full88-knowledge-real-SQL-concentrated-fix-20261024/guard_settlement_knowledge_exact_one_v1.sql`，sha256 `c3e91b9a58f0d696b180adcbe2cd69ca3f503e209db2ff26564c489f222a83b6`，与 `o15_deadline_commit_install.py` 的 `_KNOWLEDGE_GUARD_PIN` 一致 | | | |
| `dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()` | [a013:s0005](signing-a013-s0005.json)、[a013:s0006](signing-a013-s0006.json) | 函数，归档原字节：`workspace/tmp/full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql:1406`；实测函数体 sha256 `4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1`，与 `staged-o32-cost-guards.sql:29`、`:32` 断言的 `body_sha` 逐字节相同 | | | |

## 签发前仍缺的证据（与外部交付无关的部分）

即使对象来源全部落实，每项仍须补齐逐项证据，才能从「待交付」变为「已签发」：

- 真实原锁 / F0 / 0010 / I / M3 前沿。
- 正例、错语义负例、整根恢复。
- owner 与有效 ACL，writer 不变，保护表零写尝试。
- 有限动态范围闭合（`finite_dynamic_scope`）。

这些是本侧可做的取证，不依赖外部交付方。3 个归档对象的字节选择器可参照 Q60 已有的跨工作树 `original_byte_selector` 先例（`body-order-v1.json` 中 `../c9-real-reservation-worktree-20261025/...` 这类相对源），供 A/B 包登记资产时选用。

## 仍未解的结构性阻塞

Q60 正式安装仍卡在 `external:original-0010-real-I-and-M3-0009`（真实外部 I/M3 前沿本地不存在），与本文 7 个对象无关，本侧无法解开。`manifest.json` 的 `installable` 因此保持 false，预检继续以 `Q60_EXECUTOR_UNRESOLVED_BUNDLE` 拒绝。
