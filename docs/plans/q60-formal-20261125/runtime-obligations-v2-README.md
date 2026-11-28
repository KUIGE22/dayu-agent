# Q60 pending v2：两份候选源码 pin 的显式后继

本片不改原 v1 JSON/README，不刷新 F0、图、guard/batch handler 或任何 SQL；不访问 PG，不执行安装。
默认 audit/test 改验证 `runtime-obligations-v2.json`：4196857 字节，SHA `d54d08605e5058b56b33e65bd0e4142cc192a0f3369bb0cf5cb323760361e9df`。
原 `runtime-obligations-v1.json` 仍 4191825 字节、SHA `5bd4f3354bcd8b342a6d0e6933d74b03ca2dabe56c999c21145d1321ad245357`。

## 历史与当前分开验证

```bash
source .venv/bin/activate
python -m utils.audit_q60_pending_obligations
python -m utils.audit_q60_pending_obligations --print-report
```

默认命令独立核 v2 报告硬 pin、当前输入及所有原 SQL selector，重放逐项义务与候选 handler AST 证据；第二条只输出 stdout。
`build_report(root)` 生成同一 v2，`validate_report(raw, root)` 校验封存产物；均不写文件。
`validate_historical_snapshot(root)` **只验证原 v1 JSON/README 固定字节**，不读取或要求当前 runtime/prefix 匹配历史源码。
历史旧源码已变是明确事实，不是要被删除的证据；v1 不能冒充当前重放通过。

## 唯一两份 pin 变化

| 来源 | 历史字节数/SHA | 新字节数/SHA |
| --- | --- | --- |
| `utils/q60_order_runtime.py` | 7011 / `39c498966de65c7dc42c0874a24347cce104a1586ccee4540edc8f8f58454f59` | 7370 / `9be484d63dc50903d2822ec5a92d76fd51bc053f196d5d4b7df28347d702000c` |
| `utils/run_q60_ordered_prefix.py` | 10670 / `46e47ab9ed7ab22636365d6cb8056b8fc42daad523bd45ccb2ce327481c8fa65` | 17880 / `aec15316a972b8caa6b9cf1201269db7551fe45581305f94057de5c924d0ae63` |

runtime 现按类型 handler 执行 ACL/ALTER 原文一次，不再先执行原文再重复分派，仍保留原锁、已完成前驱、失败整根回滚与原生缺失身份诊断。
prefix 现接 body 图前驱、原子递归组和外部调用名前检，并按 ACL/ALTER 独立预检入口分派；静态名字 map 不裁定实现，存在性不等于 authority。
这两份整文件摘要和它们的候选函数 AST 片段已重新固定；`source_pin_changes` 逐项保存旧/新摘要、原因及前后片段证据。
其余 **26 份输入 pin 原样保留**，任何额外变化仍拒绝，不批量收养当前磁盘。

## 本报告证明与不证明

v2 的基础义务仍来自冻结 `creation-policy-v2.json`，未改逐步来源、767 身份、前后检查、原因和解除条件：
752 函数、9 类型、6 视图；原 100 阻断仍为 45 unparsed、25 ACL、13 replacement、13 generated、4 extension。
报告重放还要求这些基础事实与原 v1 完全一致，只有两个整文件 pin 和候选 handler 源码证据更新。
原 25 个候选 handler 名称不变；没有把 guard/batch 新 handler 或后续 authority 判定当作本报告已运行的事实。

当前 prefix 已经引用 body 图/递归组，但本片**未封存其新依赖完整闭包，也不纳入新 effective overlay**。
所以这里的 767/100 不是当前 body 图 overlay 的计数；`body_requires_graph_complete=false` 表示本报告没有完成此证明，不是声称主图未补正文边。
`current_source_replay_verified=true` 只表示本报告对固定源码/selector/静态证据重放成功；所有步骤仍 `not_run`、`runtime_verified_steps=0`、`runtime_handler_execution_verified=false`。

## 历史失败与后继验证分开保留

主线程提供的第一轮完整 CLI 结果：`500 passed, 1 skipped, 15 errors in 160.49s`。
原日志为 `workspace/tmp/q60-workspace-migrations-current.log`，本片没有改写或删除。
15 个 error 均在 pending fixture 拒绝 `Q60_OBLIGATION_INPUT_DRIFT:utils/q60_order_runtime.py`；原因是合法源码后继与 v1 历史 pin 不同，不是 PG 权限/业务证明通过或失败。
v2 将历史 snapshot 校验与当前重放分开，并且只接受上表两份已明确冻结的新 pin；不把旧 15 errors 抹成 PASS。
本片只运行目标纯测试与架构测试；主线程完整套件必须在本次 freeze 后另用新日志重跑，不能沿用旧 log 或中间态宣称全过。

目标验证命令：

```bash
python -m pytest tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/investment/test_architecture_boundaries.py -q
pyright utils/audit_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_pending_obligations.py
git diff --check
```

测试禁网络/数据库，覆盖逐项基础义务、两份旧新 pin、历史 snapshot 不读当前文件、历史产物单字节漂移及当前各源漂移拒绝；报告不证明 PG 已执行。

本片实际目标输出：`301 passed in 24.65s`（25 纯测试 + 276 架构）；目标 pyright `0 errors, 0 warnings, 0 informations`。完整 CLI 套件的后继整套结果仍由主线程新日志记录，不在此冒报。
