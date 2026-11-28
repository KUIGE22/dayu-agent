# Q60 实现裁定 v2：条件 guard 链

本片只固定 owner 裁定与静态原件证据；没有执行 PG、改动 graph/prefix/pending、签发正式安装回执或选择其余四组候选。
旧 `implementation-conflicts-v1.json` 仍为 663072 字节、SHA `3c4097a7d814029e1661f92c52fe8056f4ad5633cd3dba57d5ff8d72a2efaf63`；旧 README 也独立固定、保持原字节。
新 `implementation-conflicts-v2.json` 为 720135 字节、SHA `904ca1092fc7d0d3ce6e9312e49882730b058b223579cdc1604f82043ea807ea`。

## 当前入口

```bash
source .venv/bin/activate
python -m utils.audit_q60_implementation_conflicts
python -m utils.audit_q60_implementation_conflicts --print-report
```

默认命令验证新 v2；`--print-report` 只向 stdout 重放，不写产物。
`utils.audit_q60_implementation_conflicts.build_report(root)` 返回相同候选；`validate_report(root, raw)` 完整核对持有的报告。
两者均先校验并重放历史 v1，再叠加明确裁定，不刷新旧来源 pin。

供 graph/独立运行 handler 读取的固定路径是 `report["barrier_contract"]["guard_upgrade_chain"]`：

- `steps`：四项，每项有 `create_step_id/create_source_reference/create_sql/create_sha256/prosrc_sha256/native_abi_sha256`。
- `verify_do`：base 为 null；其余为 `step_id/source_reference/sql/sha256/original_error/original_sqlstate`，必须执行完整原件，不能只取 CREATE。
- `authorized_predecessor_prosrc_sha256` 是 owner 严格紧邻前驱集合；`source_do_accepted_predecessor_prosrc_sha256` 是原 DO 自己接受的集合，不能混用。
- `required_action_sequence`：`a083:s0012 → a086:s0032 → a086:s0033 → a097:s0030 → a097:s0031 → a113:s0030 → a113:s0031`。
- `terminal`：`a113:s0031`；完整 prosrc SHA 为 `f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e`。
- 四版声明 ABI SHA 均为 `0d8e37c2d787d9f1434321f6b29f406b0be7f5c759100cdfa85485cbf719e0de`，`allowed_abi_delta=[]`。
- `stable_conflict=Q60_FUNCTION_IMPLEMENTATION_CONFLICT`，`root_rollback_required=true`；原 DO 错误消息/55000 保留，不得吞错继续。

ABI SHA 是 `inspect_function` 对去 location/AS/replace 后完整 native 声明树的稳定 JSON 摘要，**不是任意目录 JSON 的摘要**；实际目录须由运行 handler 独立映射核对。
`validate_guard_predecessor(step_id, observed_prosrc_sha256, observed_abi_sha256)` 只进行纯字符串前像判定，不读目录、不执行 SQL、不证明事务回滚。

eligible DO 只接受 base；threshold DO 接受 base/eligible，但 owner 链只准紧邻 eligible；incident DO 只接受 threshold。
三份原 DO 还核 profile、F-owner/SECURITY INVOKER、两个 ALWAYS 行触发器及 deferred pairing guard；原件包含的全部检查不能被纯 hash 判定替代。
其他原依赖仍必须满足；上述七条动作不是整个安装闭包。

## 其余四组与 retained 逐字段证据

O44 两组与 execute 的原 `original395`/`005_execution.sql` 记录为 `baseline_default_step_id`，不等于后继差集签发，也不解除剩余冲突 barrier。
四组均 `effective_implementation_selected=false`；retained 无擅选版本。只有 guard 的条件末态被指定，四步仍 `conditionally_authorized_not_run`，不是正式已实跑。

retained 原 prosrc SHA 确实位于 `install.sql` 的 `a006:s0003` metadata DO，不在 CREATE 内：
该 DO 的 `frozen` 数组含目标唯一 namespace/name 条目；循环回读 pg_proc、要求唯一、比较完整 actual/entry，包含 prosrc SHA。
它同时约束整个历史目录，且被原图 `exclude_outside_fixed_fragment` 排除，不能直接搬进当前正式库。
`a006:s0008` 为对应后验 metadata DO；两条原 selector、SHA、目标数组指针、比较循环均已保留。

`retained_nested_source_evidence.abi_declaration_to_catalog_evidence` 逐项列出 native 前后字段及对应独立源 catalog 规格：

| 声明字段 | 目录规格字段与结论 |
| --- | --- |
| funcname | namespace/name 相同 |
| parameters | json→pg_catalog.json；两份规格 input_types 均为两个 pg_catalog.json，参数名/模式/数量/默认/variadic 规格同 |
| returnType | 均 void；return_type/retset 同 |
| language/volatility/strict/security/parallel | 分别为 plpgsql/i/false/true/s，同 |
| cost | 原声明省略、候选显式 100；两份规格 cost 均 100 |
| leakproof | 原声明省略、候选显式 NOT LEAKPROOF；两份规格均 false |
| SET | search_path/row_security 的 native 值及目录 config 同 |
| options_order | 声明顺序不同，对应各目录规格字段相同，不据此推断属性变化 |

完整源 catalog 条目逐字段比较除 body_sha 外均相同；prosrc 与新增 schema 分支真实不同。
这证明的是**原件预期目录规格等价**，不是实际名称绑定、PG 默认值或正式目录已验证；每项 `runtime_catalog_equivalence_verified=false`。

## 验证与剩余项

```bash
python -m pytest tests/cli/workspace_migrations/test_q60_implementation_conflicts.py tests/investment/test_architecture_boundaries.py -q
pyright utils/audit_q60_implementation_conflicts.py tests/cli/workspace_migrations/test_q60_implementation_conflicts.py
git diff --check
```

实际输出：`328 passed in 7.78s`（52 项禁网纯测试加 276 架构测试）；目标 pyright `0 errors, 0 warnings, 0 informations`，`git diff --check` 无输出、exit 0。覆盖原件、历史 pin、七动作、跳链/ABI/前驱拒绝、retained 各 ABI 字段映射和报告篡改。
原图 v1/v2 尚未消费本裁定，本工具不改图；guard 正式运行与真实回滚证明归独立 handler，pending v2/source pin 刷新另片执行。
