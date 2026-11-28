# B5 前置调查（2026-11-26）

本次只读调查不实现 handler、不改变接受判据、不启动 v7 或完整集。原设计 B5 的 71 项 = 46 离线失败 ∪ 28 trigger 返回，交集 3。当前新增运行解锁为 0。

## 1. 来源与判定边界

逐项重放 v6 not_run_after_stop_units 中610个原 CREATE FUNCTION，使用当前 `_unit_source` 与旧调查原文比较，610/610一致。46项原离线错误全部复现；绑定来自原 install-order/body-order，原始SQL、AST和SHA见 `/tmp/q60_task16/`。下文顺序是 body-order.execution_order 的零基位置，不是执行回执；缺失位置显示 None，不能认为已安装。

## 2. 46项失败根因

首个实际失败分类：(a) 已证解析器纯语法缺陷 0；(b) 目录行描述依赖 46，其中 %ROWTYPE 39，显式复合类型 7；(c) 已证真正不支持形态 0。全部首错都是对复合变量字段赋值目标的未知变量错误。这里的 b 是当前离线解析环境无真实目录，并非宣称原图没有表：46项首错类型均在图的 creator index 找到前驱候选。

例如 a011:s0001 的 v_head、a134:s0005 的 e、a073:s0005 的 result。下面逐项列出首错对应声明，不能由首错外推整个函数只有一个障碍。即使补齐 TupleDesc，后续 RECORD 合流、调用、返回和权限仍须 B4 完整证明；a 类计数0不表示永远无需增强离线解析桥。

| id | 原离线首错 | 声明形态及真实类型 | creator候选（位置） | 函数位置 |
|---|---|---|---|---|
| a011:s0001 | `"v_head.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.human_decision_safety_incident_heads` | a015:p0084(88), a015:p0084(88) | 4774 |
| a134:s0005 | `"e.event_ordinal" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligation_events` | a015:p0077(78), a015:p0077(78) | 4791 |
| a030:s0001 | `"scope.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.settlement_knowledge_heads` | a015:p0081(84), a015:p0081(84) | 4799 |
| a073:s0005 | `"result.cash_root_sha256" is not a known variable` | composite `dayu_platform.common_outcome_ledger_cuts` | a015:p0087(91), a015:p0087(91) | 5840 |
| a078:s0002 | `"expected.comparison_state" is not a known variable` | %ROWTYPE `dayu_platform.pair_deltas` | a015:p0060(61), a015:p0060(61) | 5861 |
| a078:s0004 | `"expected.created_at" is not a known variable` | %ROWTYPE `dayu_platform.pair_deltas` | a015:p0060(61), a015:p0060(61) | 5863 |
| a089:s0032 | `"scope.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.human_decision_safety_incident_heads` | a015:p0084(88), a015:p0084(88) | 5880 |
| a091:s0001 | `"item.oc_observed_as_of_at" is not a known variable` | composite `dayu_platform.human_decision_brief_input_items` | a015:p0074(75), a015:p0074(75) | 5885 |
| a068:s0013 | `"expected.created_at" is not a known variable` | %ROWTYPE `dayu_platform.common_forward_return_snapshots` | a015:p0069(70), a015:p0069(70) | 5949 |
| a072:s0006 | `"boundary.algorithm_version" is not a known variable` | %ROWTYPE `dayu_platform.assessment_calibration_metrics` | a015:p0061(62), a015:p0061(62) | 5961 |
| a101:s0004 | `"result.ineligible_finalization_state" is not a known variable` | %ROWTYPE `dayu_platform.quant_decision_batches` | a015:p0015(14), a015:p0015(14) | 5972 |
| a102:s0002 | `"expected.treatment_line_id" is not a known variable` | %ROWTYPE `dayu_platform.treatment_lines` | a015:p0067(68), a015:p0067(68) | 5988 |
| a002:s0010 | `"r.cash_before_bytes" is not a known variable` | composite `dayu_fill_control.admission_recipe_roots_v1` | a002:s0006(3717) | 6058 |
| a073:s0003 | `"result.last_transaction_economic_commit_ordinal" is not a known variable` | composite `dayu_platform.common_outcome_ledger_cuts` | a015:p0087(91), a015:p0087(91) | 6063 |
| a073:s0006 | `"item.cut_transaction_snapshot_xid" is not a known variable` | %ROWTYPE `dayu_platform.common_outcome_ledger_cuts` | a015:p0087(91), a015:p0087(91) | 6064 |
| a105:s0010 | `"expected.ledger_receipt_version" is not a known variable` | %ROWTYPE `dayu_platform.ledger_integrity_incident_verifier_receipts` | a015:p0086(90), a015:p0086(90) | 6103 |
| a002:s0011 | `"c.last_effect_bundle_sha256" is not a known variable` | composite `dayu_platform.shadow_cash_accounts` | a015:p0018(17), a015:p0018(17) | 6116 |
| a002:s0012 | `"e.cash_projection_before_root_sha256" is not a known variable` | composite `dayu_platform.execution_effect_bundles` | a015:p0068(69), a015:p0068(69) | 6117 |
| a000:s1851 | `"v_row_p.posting_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_ledger_postings` | a015:p0022(21), a015:p0022(21) | 6131 |
| a134:s0007 | `"expected.knowledge_commit_ordinal" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligation_events` | a015:p0077(78), a015:p0077(78) | 6137 |
| a070:s0001 | `"expected.input_manifest_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_portfolio_snapshots` | a015:p0056(57), a015:p0056(57) | 6193 |
| a117:s0001 | `"expected.input_manifest_sha256" is not a known variable` | %ROWTYPE `dayu_platform.portfolio_outcomes` | a015:p0057(58), a015:p0057(58) | 6196 |
| a000:s1893 | `"r.economic_state" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligations` | a015:p0023(22), a015:p0023(22) | 6228 |
| a000:s1899 | `"after_ob.economic_state" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligations` | a015:p0023(22), a015:p0023(22) | 6237 |
| a020:s0002 | `"q.tenant_id" is not a known variable` | %ROWTYPE `dayu_shadow_execution.shadow_execution_requests` | a017:s0009(6255), a017:s0009(6255) | 6367 |
| a033:s0001 | `"expected.state" is not a known variable` | %ROWTYPE `dayu_platform.unit_arm_continuation_checkpoints` | a015:p0050(51), a015:p0050(51) | 6392 |
| a041:s0004 | `"candidate.event_bytes" is not a known variable` | %ROWTYPE `dayu_platform.shadow_order_events` | a015:p0047(48), a015:p0047(48) | 6405 |
| a041:s0006 | `"order_created.order_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_orders` | a015:p0046(47), a015:p0046(47) | 6407 |
| a048:s0001 | `"credit_post.account_kind" is not a known variable` | %ROWTYPE `dayu_platform.shadow_ledger_postings` | a015:p0022(21), a015:p0022(21) | 6442 |
| a049:s0006 | `"c.tenant_id" is not a known variable` | composite `dayu_shadow_execution.shadow_commit_result_v1` | a017:s0005(6251) | 6448 |
| a057:s0005 | `"order_creation.state" is not a known variable` | %ROWTYPE `dayu_platform.shadow_orders` | a015:p0046(47), a015:p0046(47) | 6465 |
| a060:s0001 | `"debit_row.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.shadow_ledger_postings` | a015:p0022(21), a015:p0022(21) | 6486 |
| a050:s0006 | `"expected.checkpoint_id" is not a known variable` | %ROWTYPE `dayu_platform.unit_arm_continuation_checkpoints` | a015:p0050(51), a015:p0050(51) | 6554 |
| a051:s0002 | `"policy.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.quant_policy_snapshots` | a015:p0011(10), a015:p0011(10) | 6558 |
| a122:s0020 | `"allowed.is_current" is not a known variable` | %ROWTYPE `dayu_fill_control.producer_config_v1` | a122:s0005(3722), a122:s0005(3722) | 6594 |
| a036:s0001 | `"changed_cash.reserved_minor" is not a known variable` | %ROWTYPE `dayu_platform.shadow_cash_accounts` | a015:p0018(17), a015:p0018(17) | 6604 |
| a047:s0008 | `"unhashed_reservation.reservation_creation_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_reservations` | a015:p0020(19), a015:p0020(19) | 6612 |
| a057:s0009 | `"expected.state" is not a known variable` | %ROWTYPE `dayu_platform.unit_arm_continuation_checkpoints` | a015:p0050(51), a015:p0050(51) | 6619 |
| a122:s0032 | `"candidate.tenant_id" is not a known variable` | %ROWTYPE `dayu_fill_control.producer_config_v1` | a122:s0005(3722), a122:s0005(3722) | 6646 |
| a127:s0010 | `"artifact.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.quant_artifacts` | a015:p0004(3), a015:p0004(3) | 6688 |
| a127:s0011 | `"expected.state" is not a known variable` | %ROWTYPE `dayu_platform.quant_artifacts` | a015:p0004(3), a015:p0004(3) | 6689 |
| a127:s0013 | `"expected.state" is not a known variable` | %ROWTYPE `dayu_platform.quant_artifacts` | a015:p0004(3), a015:p0004(3) | 6690 |
| a061:s0006 | `"debit_row.tenant_id" is not a known variable` | %ROWTYPE `dayu_platform.shadow_ledger_postings` | a015:p0022(21), a015:p0022(21) | 6701 |
| a060:s0002 | `"bound_tx.economic_manifest_root_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_ledger_transactions` | a015:p0021(20), a015:p0021(20) | 6702 |
| a134:s0009 | `"e.knowledge_commit_ordinal" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligation_events` | a015:p0077(78), a015:p0077(78) | 6818 |
| a135:s0002 | `"ob.continuation_sha256" is not a known variable` | %ROWTYPE `dayu_platform.shadow_settlement_obligations` | a015:p0023(22), a015:p0023(22) | 6825 |

这些 creator 只是静态候选；验后必须按真实对象 OID/列描述映射到已完成 receipt，并核查候选是否真正早于当前函数。禁止建同名假类型，禁止把%ROWTYPE改成record绕过。

## 3. 28个触发器函数与全部绑定

直接 CREATE TRIGGER 命中25个函数、91个绑定；补上 a075:s0031 与 a114:s0018 及 a102:s0008 三个原始有限 DO 模板后，28个函数全部有绑定，共131个创建上下文。DO 展开仅用于调查，保留原块字节；不执行安装块，不把未来挂接当作函数创建时已有对象。按函数归类：{'仅 ROW': 23, '同时 ROW/STATEMENT': 5}。按绑定事件归类：{'BEFORE INSERT/UPDATE/DELETE ROW': 13, 'BEFORE INSERT ROW': 16, 'AFTER INSERT ROW': 2, 'BEFORE UPDATE/DELETE ROW': 40, 'BEFORE TRUNCATE STATEMENT': 44, 'BEFORE UPDATE ROW': 1, 'AFTER INSERT/UPDATE/DELETE ROW': 7, 'BEFORE UPDATE OF checkpoint_id ROW': 1, 'BEFORE UPDATE OF created_at ROW': 7}。

每个条目列出所有表/事件/WHEN与创建位置。函数体 NEW/OLD 字段来自剔除注释字符串后的 token；整体行使用另列。应用对象清单包括限定调用、类型和关系，明确是词法引用清单，不是已绑定 OID；均需 B4 分析确认。未限定 pg_catalog 调用、运算符、隐式转换也不能省略。

### a075:s0001 `dayu_platform._outcome_snapshot_state_guard_v1`

函数创建位置：3478。NEW字段：`cut_sealed_at, row_version, sealed_at, snapshot_state`；OLD字段：`as_of_at, cost_cutoff_at, cut_sealed_at, cutoff_at, row_version, snapshot_state`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
-- O33 final admission candidate for the original typed common-outcome relations.
-- Staged native metric families are rederived from their exact same-cut sources.
-- Verify the complete native child population before the only final CAS.
CREATE FUNCTION dayu_platform._outcome_snapshot_state_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a075:s0004 (3481) | `dayu_platform.common_outcome_snapshots.outcome_snapshot_state_guard_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a075:s0008 `dayu_platform._outcome_final_stage_guard_v1`

函数创建位置：3483。NEW字段：`cost_cutoff_at, cost_set_id, cost_set_sha256, cost_set_version, evaluation_version, experiment_config_sha256, experiment_id, experiment_version, horizon_id, outcome_snapshot_id, outcome_snapshot_sha256, outcome_snapshot_version, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform.common_outcome_snapshots`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._outcome_final_stage_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a075:s0031 (3502) | `dayu_platform.shadow_portfolio_snapshots.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.portfolio_outcomes.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.unit_outcomes.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.common_forward_return_snapshots.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.assessment_correctness_labels.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.pair_deltas.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.assessment_calibration_metrics.outcome_final_stage_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a075:s0018 `dayu_platform._outcome_final_source_guard_v1`

函数创建位置：3493。NEW字段：`experiment_config_sha256, experiment_id, experiment_version, tenant_id`；OLD字段：`experiment_config_sha256, experiment_id, experiment_version, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：有应用限定引用：`dayu_platform._touch_outcome_final_source_fence_v1`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._outcome_final_source_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a075:s0031 (3502) | `dayu_platform.quant_experiment_units.outcome_final_source_guard_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.agent_assessment_execution_evidence.outcome_final_source_guard_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.agent_assessments.outcome_final_source_guard_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.unit_primary_treatment_bindings.outcome_final_source_guard_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a083:s0013 `dayu_platform._require_bounded_brief_pair_v1`

函数创建位置：3558。NEW字段：`brief_input_id, brief_input_sha256, brief_input_version, precedence_ordinal, tenant_id, trace_sha256`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform.human_decision_briefs`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._require_bounded_brief_pair_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a083:s0035 (3562) | `dayu_platform.human_decision_brief_precedence_traces.require_bounded_brief_pair_v1` | AFTER INSERT ROW | `无` | 函数先于触发器 |

### a101:s0008 `dayu_platform._guard_ineligible_proposal_line_v1`

函数创建位置：3618。NEW字段：`proposal_id, proposal_sha256, proposal_version, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform.trade_proposals`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._guard_ineligible_proposal_line_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a101:s0024 (3625) | `dayu_platform.trade_proposal_lines.ineligible_proposal_line_draft_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a114:s0010 `dayu_platform._guard_brief_input_v2`

函数创建位置：3695。NEW字段：`brief_input_id, brief_input_sha256, created_at, input_item_ordinal, row_version, sealed_at, settlement_observation_cutoff_at, state, tenant_id`；OLD字段：`created_at, row_version, state`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op, tg_relid`。

表外对象：有应用限定引用：`dayu_platform.human_decision_brief_inputs`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._guard_brief_input_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a114:s0018 (3697) | `dayu_platform.human_decision_brief_inputs.trg_brief_input_insert_v2` | BEFORE INSERT ROW | `WHEN (NEW.brief_input_version = 2)` | 函数先于触发器 |
| a114:s0018 (3697) | `dayu_platform.human_decision_brief_inputs.trg_brief_input_mutate_v2` | BEFORE UPDATE/DELETE ROW | `WHEN (OLD.brief_input_version = 2)` | 函数先于触发器 |
| a114:s0018 (3697) | `dayu_platform.human_decision_brief_input_items.trg_brief_input_insert_v2` | BEFORE INSERT ROW | `WHEN (NEW.brief_input_version = 2)` | 函数先于触发器 |
| a114:s0018 (3697) | `dayu_platform.human_decision_brief_input_items.trg_brief_input_mutate_v2` | BEFORE UPDATE/DELETE ROW | `WHEN (OLD.brief_input_version = 2)` | 函数先于触发器 |

### a124:s0012 `dayu_fill_source._bind_release_approval_publisher_v1`

函数创建位置：3742。NEW字段：`publisher_login, publisher_login_oid`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_fill_source._bind_release_approval_publisher_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a124:s0016 (3746) | `dayu_fill_source.release_approvals_v1.release_approval_bind_publisher` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a124:s0014 `dayu_fill_source._deny_release_approval_mutation_v1`

函数创建位置：3744。NEW字段：`无`；OLD字段：`无`；整体NEW/OLD出现：{'new': False, 'old': False}；TG变量：`无`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a124:s0017 (3747) | `dayu_fill_source.release_approvals_v1.release_approval_deny_change` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a124:s0018 (3748) | `dayu_fill_source.release_approvals_v1.release_approval_deny_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a129:s0008 (3768) | `dayu_fill_source.source_approvals_v1.source_approval_deny_change` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a129:s0009 (3769) | `dayu_fill_source.source_approvals_v1.source_approval_deny_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |

### a146:s0001 `dayu_platform.guard_q010_storage_v1`

函数创建位置：3789。NEW字段：`assignment_mode, cost_allocation_policy_sha256, cost_allocation_policy_version, cost_base_currency, cost_recipient_manifest_sha256, created_at, eligibility_sha256, experiment_config_sha256, experiment_id, experiment_version, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256, horizon_id, minimum_window_seconds, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, positive_cost_weight_recipient_count, row_version, shared_pool_recipient_id, shared_pool_recipient_sha256, shared_pool_weight_ppm, state, stop_policy_sha256, tenant_id`；OLD字段：`assignment_mode, cost_allocation_policy_sha256, cost_allocation_policy_version, cost_base_currency, cost_recipient_manifest_sha256, created_at, eligibility_sha256, experiment_config_sha256, experiment_id, experiment_version, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256, horizon_id, minimum_window_seconds, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, positive_cost_weight_recipient_count, row_version, shared_pool_recipient_id, shared_pool_recipient_sha256, shared_pool_weight_ppm, state, stop_policy_sha256, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q010_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a146:s0006 (3794) | `dayu_platform.quant_experiments.tr_q010_storage_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a147:s0001 `dayu_platform.guard_q012_storage_v1`

函数创建位置：3795。NEW字段：`candidate_id, created_at, decision_batch_id, decision_batch_sha256, decision_batch_version, eligibility_input_sha256, eligibility_policy_sha256, eligibility_policy_version, eligibility_receipt_id, eligibility_receipt_sha256, eligibility_receipt_version, eligibility_result, evaluated_at, evidence_bundle_id, evidence_bundle_sha256, evidence_bundle_version, experiment_config_sha256, experiment_id, experiment_version, horizon_id, ineligible_reason, input_snapshot_id, input_snapshot_sha256, input_snapshot_version, last_transition_source_kind, market_event_snapshot_id, market_event_snapshot_sha256, market_event_snapshot_version, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, row_version, security_id, tenant_id, transition_source_manifest_sha256, unit_id, unit_ordinal, unit_sha256, unit_state, unit_version, valuation_snapshot_id, valuation_snapshot_sha256, valuation_snapshot_version`；OLD字段：`candidate_id, created_at, decision_batch_id, decision_batch_sha256, decision_batch_version, eligibility_input_sha256, eligibility_policy_sha256, eligibility_policy_version, eligibility_receipt_id, eligibility_receipt_sha256, eligibility_receipt_version, eligibility_result, evidence_bundle_id, evidence_bundle_sha256, evidence_bundle_version, experiment_config_sha256, experiment_id, experiment_version, horizon_id, ineligible_reason, input_snapshot_id, input_snapshot_sha256, input_snapshot_version, market_event_snapshot_id, market_event_snapshot_sha256, market_event_snapshot_version, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, row_version, security_id, tenant_id, unit_id, unit_ordinal, unit_sha256, unit_state, unit_version, valuation_snapshot_id, valuation_snapshot_sha256, valuation_snapshot_version`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q012_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a147:s0006 (3800) | `dayu_platform.quant_experiment_units.tr_q012_storage_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a148:s0001 `dayu_platform.guard_q013_storage_v1`

函数创建位置：3801。NEW字段：`batch_cutoff_at, created_at, decision_batch_id, decision_batch_sha256, decision_batch_version, eligible_unit_count, execution_closed_at, execution_failure_code, execution_row_version, execution_state, expected_slot_count, expected_unit_count, experiment_config_sha256, experiment_id, experiment_version, ineligible_expected_proposal_line_count, ineligible_expected_treatment_count, ineligible_finalization_receipt_id, ineligible_finalization_receipt_sha256, ineligible_finalization_receipt_version, ineligible_finalization_row_version, ineligible_finalization_state, ineligible_finalized_at, ineligible_proposal_line_root_sha256, ineligible_treatment_root_sha256, ineligible_unit_count, input_row_version, input_state, sealed_at, slot_manifest_root_sha256, tenant_id, unit_manifest_root_sha256`；OLD字段：`batch_cutoff_at, created_at, decision_batch_id, decision_batch_sha256, decision_batch_version, eligible_unit_count, execution_closed_at, execution_failure_code, execution_row_version, execution_state, expected_slot_count, expected_unit_count, experiment_config_sha256, experiment_id, experiment_version, ineligible_expected_proposal_line_count, ineligible_expected_treatment_count, ineligible_finalization_receipt_id, ineligible_finalization_receipt_sha256, ineligible_finalization_receipt_version, ineligible_finalization_row_version, ineligible_finalization_state, ineligible_finalized_at, ineligible_proposal_line_root_sha256, ineligible_treatment_root_sha256, ineligible_unit_count, input_row_version, input_state, sealed_at, slot_manifest_root_sha256, tenant_id, unit_manifest_root_sha256`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
-- 内部 authoring 片段；没有执行或安装授权。
CREATE FUNCTION "dayu_platform"."guard_q013_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a148:s0006 (3806) | `dayu_platform.quant_decision_batches.tr_q013_storage_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a149:s0002 `dayu_platform.guard_q012_experiment_population_v1`

函数创建位置：3808。NEW字段：`candidate_id, decision_batch_id, decision_batch_sha256, decision_batch_version, eligibility_input_sha256, eligibility_policy_sha256, eligibility_policy_version, eligibility_receipt_id, eligibility_receipt_sha256, eligibility_receipt_version, eligibility_result, evidence_bundle_id, evidence_bundle_sha256, evidence_bundle_version, experiment_config_sha256, experiment_id, experiment_version, horizon_id, ineligible_reason, input_snapshot_id, input_snapshot_sha256, input_snapshot_version, market_event_snapshot_id, market_event_snapshot_sha256, market_event_snapshot_version, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, security_id, tenant_id, unit_id, unit_ordinal, unit_sha256, unit_state, unit_version, valuation_snapshot_id, valuation_snapshot_sha256, valuation_snapshot_version`；OLD字段：`candidate_id, decision_batch_id, decision_batch_sha256, decision_batch_version, eligibility_input_sha256, eligibility_policy_sha256, eligibility_policy_version, eligibility_receipt_id, eligibility_receipt_sha256, eligibility_receipt_version, eligibility_result, evidence_bundle_id, evidence_bundle_sha256, evidence_bundle_version, experiment_config_sha256, experiment_id, experiment_version, horizon_id, ineligible_reason, input_snapshot_id, input_snapshot_sha256, input_snapshot_version, market_event_snapshot_id, market_event_snapshot_sha256, market_event_snapshot_version, policy_snapshot_id, policy_snapshot_sha256, policy_snapshot_version, security_id, tenant_id, unit_id, unit_ordinal, unit_sha256, unit_state, unit_version, valuation_snapshot_id, valuation_snapshot_sha256, valuation_snapshot_version`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_level, tg_nargs, tg_op, tg_table_name, tg_table_schema, tg_when`。

表外对象：有应用限定引用：`dayu_platform.quant_decision_batches`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_q012_experiment_population_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a150:s0028 (3839) | `dayu_platform.quant_experiment_units.tr_q012_experiment_population_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a149:s0003 `dayu_platform.guard_q013_experiment_population_v1`

函数创建位置：3809。NEW字段：`experiment_config_sha256, experiment_id, experiment_version, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`tg_level, tg_nargs, tg_op, tg_table_name, tg_table_schema, tg_when`。

表外对象：有应用限定引用：`dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_q013_experiment_population_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a150:s0029 (3840) | `dayu_platform.quant_decision_batches.tr_q013_experiment_population_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a149:s0004 `dayu_platform.guard_q010_population_freeze_v1`

函数创建位置：3810。NEW字段：`experiment_config_sha256, experiment_id, experiment_version, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256, state, tenant_id`；OLD字段：`experiment_config_sha256, experiment_id, experiment_version, frozen_materialized_unit_count, frozen_materialized_unit_manifest_root_sha256, state, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_level, tg_nargs, tg_op, tg_table_name, tg_table_schema, tg_when`。

表外对象：有应用限定引用：`dayu_platform.experiment_frozen_unit_population_root_v1`, `dayu_platform.quant_decision_batches`, `dayu_platform.quant_experiment_units`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_q010_population_freeze_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a150:s0030 (3841) | `dayu_platform.quant_experiments.tr_q010_population_freeze_v1` | BEFORE UPDATE ROW | `无` | 函数先于触发器 |

### a149:s0005 `dayu_platform.guard_experiment_population_frozen_exact_v1`

函数创建位置：3811。NEW字段：`experiment_id, experiment_version, tenant_id`；OLD字段：`experiment_id, experiment_version, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_level, tg_nargs, tg_op, tg_table_name, tg_table_schema, tg_when`。

表外对象：有应用限定引用：`dayu_platform.experiment_frozen_unit_population_root_v1`, `dayu_platform.quant_decision_batches`, `dayu_platform.quant_experiment_units`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_experiment_population_frozen_exact_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a150:s0031 (3842) | `dayu_platform.quant_experiments.ct_experiment_population_frozen_exact` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a150:s0032 (3843) | `dayu_platform.quant_experiment_units.ct_experiment_population_frozen_exact` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a150:s0033 (3844) | `dayu_platform.quant_decision_batches.ct_experiment_population_frozen_exact` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a132:s0011 `dayu_platform._guard_staged_ledger_incident_v1`

函数创建位置：4691。NEW字段：`created_at, experiment_config_sha256, experiment_id, experiment_version, head_incident_commit_ordinal, head_incident_commit_sha256, head_incident_manifest_root_sha256, incident_commit_ordinal, incident_commit_sha256, incident_id, incident_manifest_root_sha256, incident_sha256, incident_version, prior_incident_commit_ordinal, prior_incident_commit_sha256, prior_incident_manifest_root_sha256, row_version, tenant_id, updated_at`；OLD字段：`experiment_config_sha256, experiment_id, experiment_version, head_incident_commit_ordinal, row_version, tenant_id, updated_at`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op, tg_table_name`。

表外对象：有应用限定引用：`dayu_platform.human_decision_safety_incident_heads`, `dayu_platform.knowledge_incident_genesis_commit_preimage_v1`, `dayu_platform.knowledge_incident_genesis_root_preimage_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._guard_staged_ledger_incident_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a132:s0012 (4692) | `dayu_platform.human_decision_safety_incident_receipts.staged_ledger_incident_mutation_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a132:s0013 (4693) | `dayu_platform.human_decision_safety_incident_commits.staged_ledger_incident_mutation_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a132:s0014 (4694) | `dayu_platform.human_decision_safety_incident_heads.staged_ledger_incident_mutation_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a132:s0015 (4695) | `dayu_platform.human_decision_safety_incident_receipts.staged_ledger_incident_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a132:s0016 (4696) | `dayu_platform.human_decision_safety_incident_commits.staged_ledger_incident_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a132:s0017 (4697) | `dayu_platform.human_decision_safety_incident_heads.staged_ledger_incident_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |

### a008:s0035 `dayu_platform.guard_model_cost_set_relations_v1`

函数创建位置：4726。NEW字段：`cost_set_id, cost_set_version, experiment_config_sha256, experiment_id, experiment_version, tenant_id`；OLD字段：`cost_set_id, cost_set_version, experiment_config_sha256, experiment_id, experiment_version, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_nargs, tg_op, tg_relid`。

表外对象：有应用限定引用：`dayu_platform.agent_research_invocations`, `dayu_platform.cost_provider_bpchar_value_json_v1`, `dayu_platform.cost_provider_i64_value_json_v1`, `dayu_platform.cost_provider_text_value_json_v1`, `dayu_platform.cost_provider_timestamp_value_json_v1`, `dayu_platform.cost_provider_uuid_value_json_v1`, `dayu_platform.cost_resolution_knowledge_heads`, `dayu_platform.experiment_cost_allocation_entries`, `dayu_platform.experiment_cost_allocation_sets`, `dayu_platform.model_cost_entry_fields_v1`, `dayu_platform.model_cost_knowledge_cuts`, `dayu_platform.model_cost_population_invocation_fields_v1`, `dayu_platform.model_cost_population_unit_fields_v1`, `dayu_platform.model_cost_request_preimage_v1`, `dayu_platform.model_cost_set_entries`, `dayu_platform.model_cost_set_preimage_v1`, `dayu_platform.model_cost_sets`, `dayu_platform.model_invocation_cost_resolutions`, `dayu_platform.quant_decision_batches`, `dayu_platform.quant_experiment_arms`, `dayu_platform.quant_experiment_units`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_model_cost_set_relations_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path=pg_catalog, dayu_platform
SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a009:s0001 (4732) | `dayu_platform.model_cost_sets.ct_model_cost_set_manifest_exact_q070_v1` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a009:s0002 (4733) | `dayu_platform.model_cost_set_entries.ct_model_cost_set_manifest_exact_q071_v1` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a011:s0001 `dayu_platform.guard_incident_knowledge_exact_one_v1`

函数创建位置：4774。NEW字段：`experiment_config_sha256, experiment_id, experiment_version, incident_commit_ordinal, incident_id, incident_version, tenant_id`；OLD字段：`experiment_config_sha256, experiment_id, experiment_version, incident_commit_ordinal, incident_id, incident_version, tenant_id`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_level, tg_nargs, tg_op, tg_relid, tg_when`。

表外对象：有应用限定引用：`dayu_platform.agent_research_invocation_results`, `dayu_platform.agent_research_invocations`, `dayu_platform.human_decision_safety_incident_commits`, `dayu_platform.human_decision_safety_incident_heads`, `dayu_platform.human_decision_safety_incident_receipts`, `dayu_platform.knowledge_incident_commit_preimage_v1`, `dayu_platform.knowledge_incident_content_preimage_v1`, `dayu_platform.knowledge_incident_genesis_commit_preimage_v1`, `dayu_platform.knowledge_incident_genesis_root_preimage_v1`, `dayu_platform.knowledge_incident_manifest_preimage_v1`, `dayu_platform.knowledge_incident_subject_preimage_v1`, `dayu_platform.ledger_integrity_incident_verifier_receipts`, `dayu_platform.model_invocation_cost_resolutions`, `dayu_platform.organizations`, `dayu_platform.provider_bill_matches`, `dayu_platform.security_database_denial_authorities`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_incident_knowledge_exact_one_v1()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a013:s0003 (4775) | `dayu_platform.human_decision_safety_incident_receipts.ct_incident_knowledge_exact_one` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a013:s0004 (4776) | `dayu_platform.human_decision_safety_incident_commits.ct_incident_knowledge_exact_one` | AFTER INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### a069:s0013 `dayu_platform._validate_outcome_calendar_grid_approval_v1`

函数创建位置：5845。NEW字段：`approved_at, experiment_config_sha256, experiment_id, experiment_version, outcome_snapshot_id, outcome_snapshot_sha256, outcome_snapshot_version, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform._derive_outcome_calendar_grid_v1`, `dayu_platform.common_outcome_snapshots`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._validate_outcome_calendar_grid_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a069:s0014 (5846) | `dayu_platform.staged_outcome_calendar_approvals_v1.staged_outcome_calendar_validate_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a077:s0017 `dayu_platform._validate_outcome_mark_grid_approval_v1`

函数创建位置：5853。NEW字段：`approved_at, experiment_config_sha256, experiment_id, experiment_version, outcome_snapshot_id, outcome_snapshot_sha256, outcome_snapshot_version, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform._derive_approved_outcome_mark_grid_v1`, `dayu_platform.common_outcome_snapshots`, `dayu_platform.quant_experiments`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._validate_outcome_mark_grid_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a077:s0018 (5854) | `dayu_platform.staged_outcome_mark_grid_approvals_v1.staged_outcome_mark_grid_validate_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a105:s0009 `dayu_platform._guard_staged_t1_integrity_receipt_v1`

函数创建位置：5995。NEW字段：`无`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`tg_op`。

表外对象：有应用限定引用：`dayu_platform._valid_staged_t1_ledger_integrity_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform._guard_staged_t1_integrity_receipt_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a105:s0027 (6000) | `dayu_platform.ledger_integrity_incident_verifier_receipts.staged_t1_q84_receipt_immutable_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a105:s0028 (6001) | `dayu_platform.ledger_integrity_incident_verifier_receipts.staged_t1_q84_receipt_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |

### a017:s0016 `dayu_shadow_execution._immutable_request_v1`

函数创建位置：6263。NEW字段：`无`；OLD字段：`无`；整体NEW/OLD出现：{'new': False, 'old': False}；TG变量：`无`。

表外对象：未检出应用限定引用；仍有系统表达式/异常语义，需绑定核查。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_shadow_execution._immutable_request_v1() RETURNS trigger
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a029:s0004 (6264) | `dayu_platform.unit_arm_checkpoint_observation_receipts.brief_pending_checkpoint_receipt_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a029:s0005 (6265) | `dayu_platform.unit_arm_checkpoint_observation_receipts.brief_pending_checkpoint_receipt_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a066:s0018 (6268) | `dayu_platform.staged_confidence_partition_approvals_v1.staged_confidence_partition_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a066:s0019 (6269) | `dayu_platform.staged_confidence_partition_approvals_v1.staged_confidence_partition_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a067:s0018 (6272) | `dayu_platform.staged_calibration_interval_approvals_v1.staged_calibration_interval_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a067:s0019 (6273) | `dayu_platform.staged_calibration_interval_approvals_v1.staged_calibration_interval_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a068:s0007 (6276) | `dayu_platform.staged_forward_market_bindings_v1.staged_forward_market_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a068:s0008 (6277) | `dayu_platform.staged_forward_market_bindings_v1.staged_forward_market_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a068:s0027 (6280) | `dayu_platform.common_forward_return_snapshots.common_forward_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a068:s0028 (6281) | `dayu_platform.common_forward_return_snapshots.common_forward_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a070:s0005 (6284) | `dayu_platform.shadow_portfolio_snapshots.outcome_cash_snapshot_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a070:s0006 (6285) | `dayu_platform.shadow_portfolio_snapshots.outcome_cash_snapshot_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a073:s0024 (6289) | `dayu_platform.common_outcome_ledger_cuts.common_outcome_ledger_cut_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a073:s0025 (6290) | `dayu_platform.common_outcome_ledger_cuts.common_outcome_ledger_cut_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a075:s0005 (6293) | `dayu_platform.common_outcome_snapshots.outcome_snapshot_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a076:s0010 (6296) | `dayu_outcome_held.valuation_evidence_v1.held_evidence_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a076:s0011 (6297) | `dayu_outcome_held.valuation_evidence_v1.held_evidence_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a069:s0008 (6300) | `dayu_platform.staged_outcome_calendar_approvals_v1.staged_outcome_calendar_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a069:s0009 (6301) | `dayu_platform.staged_outcome_calendar_approvals_v1.staged_outcome_calendar_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a077:s0012 (6304) | `dayu_platform.staged_outcome_mark_grid_approvals_v1.staged_outcome_mark_grid_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a077:s0013 (6305) | `dayu_platform.staged_outcome_mark_grid_approvals_v1.staged_outcome_mark_grid_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a083:s0016 (6309) | `dayu_platform.staged_bounded_brief_registry_reviews_v1.bounded_brief_registry_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a083:s0017 (6310) | `dayu_platform.staged_bounded_brief_registry_reviews_v1.bounded_brief_registry_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a083:s0033 (6313) | `dayu_platform.human_decision_briefs.bounded_brief_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a083:s0034 (6314) | `dayu_platform.human_decision_brief_precedence_traces.bounded_brief_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a086:s0027 (6317) | `dayu_platform.staged_eligible_brief_pause_registry_reviews_v2.eligible_brief_pause_review_no_change_v2` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a086:s0028 (6318) | `dayu_platform.staged_eligible_brief_pause_registry_reviews_v2.eligible_brief_pause_review_no_truncate_v2` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a087:s0015 (6321) | `dayu_platform.staged_brief_external_gate_approvals_v1.staged_brief_external_gate_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a087:s0016 (6322) | `dayu_platform.staged_brief_external_gate_approvals_v1.staged_brief_external_gate_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a097:s0025 (6325) | `dayu_platform.staged_threshold_brief_pause_registry_reviews_v3.threshold_brief_pause_review_no_change_v3` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a097:s0026 (6326) | `dayu_platform.staged_threshold_brief_pause_registry_reviews_v3.threshold_brief_pause_review_no_truncate_v3` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a100:s0012 (6329) | `dayu_platform.unit_arm_continuation_checkpoints.ineligible_checkpoint_no_change_v1` | BEFORE UPDATE/DELETE ROW | `WHEN (OLD.state='INELIGIBLE_NO_EFFECT_CLOSED')` | 函数先于触发器 |
| a100:s0013 (6330) | `dayu_platform.unit_arm_continuation_checkpoints.ineligible_checkpoint_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a101:s0025 (6333) | `dayu_platform.trade_proposal_lines.ineligible_proposal_line_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a101:s0026 (6334) | `dayu_platform.trade_proposals.ineligible_proposal_no_change_v1` | BEFORE UPDATE/DELETE ROW | `WHEN (OLD.state IN ('SEALED','FAILED_CLOSED'))` | 函数先于触发器 |
| a102:s0011 (6337) | `dayu_platform.treatment_lines.ineligible_treatment_no_change_v1` | BEFORE UPDATE/DELETE ROW | `WHEN (OLD.eligibility_disposition='INELIGIBLE')` | 函数先于触发器 |
| a102:s0012 (6338) | `dayu_platform.treatment_lines.ineligible_treatment_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a103:s0011 (6341) | `dayu_platform.unit_arm_continuation_checkpoints.ineligible_unit_checkpoint_identity_v1` | BEFORE UPDATE OF checkpoint_id ROW | `无` | 函数先于触发器 |
| a110:s0016 (6343) | `dayu_platform.staged_p09_precedence_registry_reviews_v9.p09_precedence_review_no_change_v9` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a110:s0017 (6344) | `dayu_platform.staged_p09_precedence_registry_reviews_v9.p09_precedence_review_no_truncate_v9` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a112:s0014 (6347) | `dayu_platform.staged_p09_history_capacity_profiles_v1.staged_p09_history_capacity_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a112:s0015 (6348) | `dayu_platform.staged_p09_history_capacity_profiles_v1.staged_p09_history_capacity_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a113:s0025 (6351) | `dayu_platform.staged_p09_brief_pause_registry_reviews_v4.p09_brief_pause_review_no_change_v4` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a113:s0026 (6352) | `dayu_platform.staged_p09_brief_pause_registry_reviews_v4.p09_brief_pause_review_no_truncate_v4` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a017:s0018 (6357) | `dayu_shadow_execution.shadow_execution_requests.shadow_execution_request_immutable` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a045:s0008 (6424) | `dayu_shadow_execution.buy_admission_replay_v1.buy_admission_replay_v1_no_change` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a045:s0009 (6425) | `dayu_shadow_execution.buy_admission_replay_v1.buy_admission_replay_v1_no_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a062:s0013 (6500) | `dayu_shadow_execution.buy_fill_replay_v1.fill_replay_no_change` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a062:s0014 (6501) | `dayu_shadow_execution.buy_fill_replay_v1.fill_replay_no_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a028:s0018 (6532) | `dayu_shadow_execution.published_brief_acknowledgements_v1.published_brief_ack_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a028:s0019 (6533) | `dayu_shadow_execution.published_brief_acknowledgements_v1.published_brief_ack_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a075:s0031 (3502) | `dayu_platform.shadow_portfolio_snapshots.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.shadow_portfolio_snapshots.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.portfolio_outcomes.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.portfolio_outcomes.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.unit_outcomes.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.unit_outcomes.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.common_forward_return_snapshots.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.common_forward_return_snapshots.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.assessment_correctness_labels.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.assessment_correctness_labels.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.pair_deltas.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.pair_deltas.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.assessment_calibration_metrics.outcome_final_no_change_v1` | BEFORE UPDATE/DELETE ROW | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.assessment_calibration_metrics.outcome_final_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.quant_experiment_units.outcome_final_source_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.agent_assessment_execution_evidence.outcome_final_source_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.agent_assessments.outcome_final_source_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a075:s0031 (3502) | `dayu_platform.unit_primary_treatment_bindings.outcome_final_source_no_truncate_v1` | BEFORE TRUNCATE STATEMENT | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.quant_experiments.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.quant_decision_batches.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.quant_experiment_units.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.quant_experiment_arms.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.shadow_portfolios.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.baseline_allocation_batches.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |
| a102:s0008 (3628) | `dayu_platform.baseline_allocation_lines.ineligible_treatment_source_stamp_v1` | BEFORE UPDATE OF created_at ROW | `无` | 待核（不在执行序列/顺序异常） |

### a028:s0013 `dayu_shadow_execution._guard_published_brief_ack_v1`

函数创建位置：6527。NEW字段：`actor_id, brief_id, brief_sha256, brief_version, operation_id, recorded_at, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`无`。

表外对象：有应用限定引用：`dayu_platform.human_decision_briefs`, `dayu_shadow_execution.human_review_actions`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_shadow_execution._guard_published_brief_ack_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a028:s0016 (6530) | `dayu_shadow_execution.published_brief_acknowledgements_v1.published_brief_ack_insert_guard_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### a122:s0020 `dayu_fill_control._guard_config_history_v1`

函数创建位置：6594。NEW字段：`is_current, retired_at, row_version`；OLD字段：`is_current, retired_at, row_version`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op, tg_table_name`。

表外对象：有应用限定引用：`dayu_fill_control.producer_config_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_fill_control._guard_config_history_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a122:s0021 (6595) | `dayu_fill_control.producer_config_v1.guard_producer_config_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a122:s0022 (6596) | `dayu_fill_control.request_config_binding_v1.guard_request_config_binding_v1` | BEFORE UPDATE/DELETE ROW | `无` | 函数先于触发器 |
| a122:s0023 (6597) | `dayu_fill_control.producer_config_v1.guard_producer_config_v1_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |
| a122:s0024 (6598) | `dayu_fill_control.request_config_binding_v1.guard_request_config_binding_v1_truncate` | BEFORE TRUNCATE STATEMENT | `无` | 函数先于触发器 |

### a122:s0034 `dayu_fill_control._bind_fill_request_config_v1`

函数创建位置：6648。NEW字段：`request_id, request_record_sha256, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`tg_op, tg_relid`。

表外对象：有应用限定引用：`dayu_fill_control._assert_fill_config_tenant_v1`, `dayu_fill_control._lock_fill_config_tenant_v1`, `dayu_fill_control._verified_fill_config_hash_v1`, `dayu_fill_control.producer_config_v1`, `dayu_fill_control.request_config_binding_v1`, `dayu_shadow_execution._request_hash_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_fill_control._bind_fill_request_config_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a122:s0045 (6659) | `dayu_shadow_execution.shadow_execution_requests.bind_fill_request_config_v1` | AFTER INSERT ROW | `无` | 函数先于触发器 |

### a127:s0011 `dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1`

函数创建位置：6689。NEW字段：`created_at, inline_bytes, row_version, schema_name, sealed_at, state, tenant_id`；OLD字段：`row_version, schema_name, state`；整体NEW/OLD出现：{'new': True, 'old': True}；TG变量：`tg_op`。

表外对象：有应用限定引用：`dayu_platform._rr_t_uuid_2a898bc9`, `dayu_platform.parse_pg_retained_canonical_document_v1`, `dayu_platform.quant_artifacts`, `dayu_shadow_execution._assert_application_v1`, `dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a127:s0023 (6716) | `dayu_platform.quant_artifacts.guard_shadow_buy_simulation_intent_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

### provider-input-v2:c19 `dayu_platform.guard_provider_bill_chain_relations_v1`

函数创建位置：6890。NEW字段：`availability_kind, availability_observed_at, availability_receipt_bytes, availability_receipt_id, availability_receipt_sha256, availability_receipt_version, availability_valid_until, bill_batch_id, bill_batch_version, bill_line_sha256, bill_match_generation, bill_operation_id, billing_status, created_at, experiment_config_sha256, experiment_id, experiment_version, intent_sha256, invocation_id, invocation_version, logical_model, match_id, match_sha256, match_version, pending_next_check_at, pending_observed_at, pending_poll_generation, pending_receipt_bytes, pending_receipt_id, pending_receipt_sha256, pending_receipt_version, pending_valid_until, physical_model, pricing_snapshot_id, pricing_snapshot_sha256, pricing_snapshot_version, prior_billing_status, prior_match_id, prior_match_sha256, prior_match_version, provider_account_digest, provider_account_version, provider_bill_line_id, provider_billing_account_id, provider_code, provider_operation_id, provider_operation_identity_sha256, provider_operation_identity_state, request_lifecycle_ordinal, request_lifecycle_state, request_ordinal, request_receipt_sha256, route_digest, source_kind, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`tg_nargs, tg_op, tg_relid`。

表外对象：有应用限定引用：`dayu_platform.agent_research_invocations`, `dayu_platform.model_provider_request_receipts`, `dayu_platform.provider_bill_availability_preimage_v1`, `dayu_platform.provider_bill_import_batches`, `dayu_platform.provider_bill_lines`, `dayu_platform.provider_bill_match_preimage_v1`, `dayu_platform.provider_bill_matches`, `dayu_platform.provider_bill_pending_preimage_v1`, `dayu_platform.provider_billing_accounts`, `dayu_platform.provider_operation_identity_preimage_v1`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path=pg_catalog, dayu_platform
SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a009:s0003 (6892) | `dayu_platform.provider_bill_matches.tr_provider_bill_digest_chain_v1` | BEFORE INSERT ROW | `无` | 函数先于触发器 |

### provider-input-v2:c20 `dayu_platform.guard_security_denial_shape_v1`

函数创建位置：6894。NEW字段：`attempted_tenant_id, authenticated_principal_digest, authorized_tenant_id, backend_pid, database_denial_receipt_sha256, denial_canonical_bytes, denial_committed_at, denial_id, denial_observed_at, denial_operation_code, denial_subject_sha256, denial_version, denied_function_identity_sha256, denied_function_oid, denied_session_id, parent_denial_id, parent_denial_subject_sha256, parent_denial_version, record_kind, security_receipt_id, security_receipt_sha256, security_receipt_version, sqlstate, tenant_id`；OLD字段：`无`；整体NEW/OLD出现：{'new': True, 'old': False}；TG变量：`tg_nargs, tg_op, tg_relid`。

表外对象：有应用限定引用：`dayu_platform.security_database_denial_authorities`。

函数配置（原头部）：
```sql
CREATE FUNCTION dayu_platform.guard_security_denial_shape_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path=pg_catalog, dayu_platform
SET row_security=on
```

| trigger节点（位置） | 表/触发器名 | 环境 | WHEN | 图顺序 |
|---|---|---|---|---|
| a009:s0004 (6896) | `dayu_platform.security_database_denial_authorities.tr_q083_denial_verified_shape_v1` | BEFORE INSERT/UPDATE/DELETE ROW | `无` | 函数先于触发器 |

## 4. 触发器全环境验后清单

- 来源：原函数和触发器字节身份、图节点、表/类型/调用前驱receipt、函数先创建与后续挂接义务闭合；DO模板逐展开项与最终目录逐项对照。
- 表描述：relid/relkind/namespace/owner，继承及分区、列attnum/type/typmod/collation/dropped/generated/identity、整行类型、列权限、约束/默认值/RLS/rules及重写依赖；不得用同名表替代。
- pg_trigger：tgfoid、tgrelid、tgtype（事件/时机/级别）、tgattr（UPDATE OF）、tgqual、tgenabled、tgisinternal、约束触发器tgconstraint/tgconstrrelid/tgdeferrable/tginitdeferred、分区父子、tgparentid。
- NEW/OLD：每个表×事件逐上下文推导字段；INSERT无OLD、DELETE无NEW、STATEMENT没有行值；整行与NULL状态不能只给一个静态万能record。TG_OP/TG_WHEN/TG_LEVEL/TG_RELID/TG_TABLE_NAME/TG_TABLE_SCHEMA/TG_NARGS/TG_ARGV全部按原挂接核查。
- 转换表：tgoldtable/tgnewtable 与 REFERENCING 名称、事件合法性、列描述与SQL作用域；本次绑定AST中未见转换表或trigger参数，仍须验目录为空，不能默认忽略。tgargs字节、参数个数与编码必须核对。
- 函数：proconfig中的search_path/row_security/TimeZone及其它GUC，SECURITY DEFINER/invoker、实际owner/ACL、角色与表列访问权限、临时schema可见性、pg_catalog版本；配置不重写。
- 正文：B4全路径数据流、EXCEPTION/循环/返回NEW或OLD的ABI、全部调用与运算符绑定、SQL原分析/重写树、表外对象授权与前驱证明；禁止执行原业务触发器取代静态全路径证明。
- 目录差量：pg_proc/pg_trigger/pg_depend/pg_shdepend及其它目录变化精确解释；挂接前后receipt、失败同根回滚、缺证据拒绝；未来/图外挂接不在已证明范围。

## 5. 自有 PG16.14 取证

容器 q60-task16-pg-20261126，postgres:16.14-bookworm，network none，无端口无宿主卷。原始证据在 probe.sql/probe.log/container-identity.txt。真实系统目录 pg_catalog.pg_class%ROWTYPE 的 relname赋值 CREATE及执行成功；同源离线解析结果为 `"r.relname" is not a known variable`，直接证明目录记录字段能力与语法合法性不同。不存在 dayu_platform 的行声明在编译期报3F000；触发器探针 CREATE FUNCTION/CREATE TRIGGER成功，INSERT在NEW.absent赋值时报42703，证明创建成功不等于字段验后。探针是独立最小案例，不替代原71项验收，没有合成原图同名类型。所有探针事务回滚，pg_proc残留计数0。容器已删除并核查不存在。

## 6. 收益、难度与建议

建议值得做，但把B5拆成目录感知行绑定与触发器环境两步，保留最后集成。46项没有证据表明需要46种语法补丁。先复用B4已验证的TupleDesc/数据流与公共PG分析桥，接入真实图内前驱；再做28项触发器环境闭合。

| 类别 | 目标数 | 难度与建议 |
|---|---:|---|
| 非trigger的目录行字段 | 43（46减交集3） | 中高；39个%ROWTYPE及7个显式复合声明属于统一目录行绑定机制，数目交叠见逐项清单。B4若已采用目录感知过程AST并完整覆盖全路径，这43项可复用而无需新增过程语法；若仍依赖离线AST成功作为前置，则不能自动覆盖 |
| trigger且离线失败 | 3：a011:s0001、a122:s0020、a127:s0011 | 高；先解真实行声明，再逐挂接环境验后，不能只靠B4放行 |
| trigger且离线成功 | 25 | 高；过程AST已可得，仍需多表/事件/级别环境、未来挂接义务与最终目录对照 |
| 已证应永久拒绝的形态 | 0 | 不因本次未发现就提前承诺任意record/动态SQL |

43项潜在复用的精确id：`a134:s0005`, `a030:s0001`, `a073:s0005`, `a078:s0002`, `a078:s0004`, `a089:s0032`, `a091:s0001`, `a068:s0013`, `a072:s0006`, `a101:s0004`, `a102:s0002`, `a002:s0010`, `a073:s0003`, `a073:s0006`, `a105:s0010`, `a002:s0011`, `a002:s0012`, `a000:s1851`, `a134:s0007`, `a070:s0001`, `a117:s0001`, `a000:s1893`, `a000:s1899`, `a020:s0002`, `a033:s0001`, `a041:s0004`, `a041:s0006`, `a048:s0001`, `a049:s0006`, `a057:s0005`, `a060:s0001`, `a050:s0006`, `a051:s0002`, `a036:s0001`, `a047:s0008`, `a057:s0009`, `a122:s0032`, `a127:s0010`, `a127:s0013`, `a061:s0006`, `a060:s0002`, `a134:s0009`, `a135:s0002`。

因此B4完成后可自动复用的是这43项的语法/数据流能力，不能无条件声称43项已解锁；输入类型、对象前驱、全部绑定证据和默认分派仍需逐项验收。B5专有增量上限是28个触发器函数，原B5总体上限71。原设计10–18轮是粗估，当前调查不能证明工时缩短；不建议另造一套PL绑定器。先以单表NEW/OLD、statement纯拒绝函数验证环境契约，再扩至多表及DO安装义务。优先复用B4，若公共分析桥不能提供真实目录符号表和完整树则停在拒绝，不为收益弱化门槛。

## 7. 边界与未覆盖项

仅新增本文档及/tmp/q60_task16产物。未修改代码、测试、README、历史v1–v6或runtime-obligations，未暂存/提交/推送，未启动v7。无需运行全仓测试/pyright（无代码变更）。只读摘要复核见verification.json：已有文件无本任务改写。未安装原71项、未执行其业务正文、未证明实际运行可接受；表外清单为源引用调查，精确OID/权限/重写绑定留给后续实现。
