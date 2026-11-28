# Q60 pending v3：native CHECK 接线后的显式来源后继

## 完整性声明／变更记录（task5 原地覆盖）

**本版已不再是原始 v3 的封存见证。** task5 于 2026-11-26 在原路径重新生成
`runtime-obligations-v3.json`：原记录身份为 4206459 bytes、SHA256
`9441d1d11a65264b7197774e6725687af313f400d068550fe36d9c75b7bc022c`；现文件为 4214368 bytes、
SHA256 `596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb`。
`utils/audit_q60_pending_obligations.py` 中的 `_REPORT_SHA` 当时也同步改为新值。

起因是 task4 已修改 handler 来源，旧 v3 固定的旧字节随之过时。相关变更文件须逐项保留在记录中：

- task4 后进入现行 v3 `source_pin_changes` 的来源：`utils/q60_post_create.py`、
  `utils/q60_function_post_create.py`、`utils/q60_table_post_create.py`、`utils/q60_type_view.py`、
  `utils/q60_alter_post_create.py`。
- task5 为处理同步暴露的回归又修改了 `utils/q60_guard_upgrade.py`、
  `utils/q60_surgery_post_create.py` 和报告生成器 `utils/audit_q60_pending_obligations.py`。
  这三份是本次覆盖的相关来源，但并非都是现行 JSON `input_pins` 中的 handler pin；
  不应把生成器自身的改动冒充成独立见证。

这是**同一工作单元内的自我刷新**，当时没有独立第二来源或封存见证。旧 v3 字节未留底且已丢失，
现在无法对旧 v3 做独立复算。因此现 v3 只能证明“对当前源码的重放自洽”，不是任何历史证据，
也不能证明旧 v3 的内容或身份。这次原地覆盖在 task5 汇报时没有向用户报告，是 Claude 后续复核时发现的。

今后任何源码变更若使报告需要重算，必须新建 `runtime-obligations-v4.json`（后续依次递增版本号）
并新增对应 README 变更段；**不得再原地覆盖任何已有版本**。

本片只治理冻结 `creation-policy-v2.json` 的基础义务及候选源码证据，不是安装器、当前正文图闭包证明或PG运行报告。
默认入口验证 `runtime-obligations-v3.json`：4206459 bytes，SHA256 `9441d1d11a65264b7197774e6725687af313f400d068550fe36d9c75b7bc022c`。
**此句为原始 v3 历史记载，已过时；当前身份以上述完整性声明为准。**
不修改任何旧SQL、旧v1/v2 JSON/README或F0冻结身份，不连接数据库。

## 当前入口与历史快照

```bash
source .venv/bin/activate
python -m utils.audit_q60_pending_obligations
python -m utils.audit_q60_pending_obligations --print-report
```

默认命令核v3固定报告摘要、当前34项输入pin、原SQL selector及候选handler AST片段，然后打印基础计数。
`--print-report` 只将重算报告输出到stdout；两种方式均不写文件。
`build_report(root)` 重放同一v3，`validate_report(raw, root)` 核固定摘要及独立重放字节，不能自我刷新pin。

`validate_historical_snapshot(root, version=1)` 和 `version=2` 分别只读取该版历史JSON/README。
历史handler的旧摘要不要求匹配当前源码；历史snapshot通过不代表当前源码重放或运行通过。
v3重放会同时验证两版历史snapshot和当时28项输入声明，并以v2而非v1作为本轮来源变化的比较基准。

| 保持不变的历史产物 | bytes | SHA256 |
| --- | ---: | --- |
| `runtime-obligations-v1.json` | 4191825 | `5bd4f3354bcd8b342a6d0e6933d74b03ca2dabe56c999c21145d1321ad245357` |
| `runtime-obligations-README.md` | 9687 | `8aa4a55679a8bc94ef3f466442c54b0af01800058075db5a4971ae886cc5cde1` |
| `runtime-obligations-v2.json` | 4196857 | `d54d08605e5058b56b33e65bd0e4142cc192a0f3369bb0cf5cb323760361e9df` |
| `runtime-obligations-v2-README.md` | 4835 | `1b48ef14ec84ed0106261f2dcfd15211971823d0d8e1b9c73477e3c8ca8fd9bd` |

## 四份显式来源变化

**本节保留的“四份”数字及表格是原始 v3 历史记载，已过时；现行自洽重放中的七份变更来源以上述完整性声明为准。**

`source_pin_changes` 恰好四项，每项保存v2旧size/SHA、当前新size/SHA、变更原因和25个原候选handler中相关函数的前后AST片段证据。
v2的runtime/prefix两项历史更新继续保留在原v2快照，不冒领为本轮更新；`q60_order_runtime.py` 的v2 pin保持不变。

| 来源 | v2旧bytes/SHA256 | v3新bytes/SHA256 |
| --- | --- | --- |
| `utils/run_q60_ordered_prefix.py` | 17880 / `aec15316a972b8caa6b9cf1201269db7551fe45581305f94057de5c924d0ae63` | 18377 / `f12c289982d035d9d11c13938cc1a58b800d42320705a88b94fc14683b6d3e6f` |
| `utils/run_q60_creation_slice.py` | 16386 / `92f60b8a3fc043a4ba9283b3ff88c886dcd252b674ea8b63c49bda237be299aa` | 16666 / `3aee80a6c973f87311f8c636366cf14236e08d9670dc6e4e9147c3497bcc1856` |
| `utils/q60_post_create.py` | 27847 / `b3d68cfa7970df5879868df5cac743ab6edbb9d0fd1052dbca1b123571eb0b66` | 28375 / `c0706efc7a74bdf04a641668c9fdfefbd13b9f116518b741838dbf05afc482f8` |
| `utils/q60_table_post_create.py` | 12804 / `c62213809229b796ced69cbc799beab0bc64686662ff7a4547e80679f6341e96` | 13051 / `90917dabb6b5e1fe34fcf66a5be00c4474100bdd01b1261ad7e9c58f9ace8404` |

prefix对CHECK新增native预检/验后分派；所有步骤验后仍比独立protected核心摘要，非CHECK保留原类型守卫。
slice接native CHECK分派及protected/preflight；两条探针的原根均固定 `search_path=pg_catalog,pg_temp`。
`q60_post_create` 的snapshot函数显式 `pg_catalog` 限定；`capture_table_catalog` 在actual前像加入独立核心绑定摘要和CHECK解析环境。
这四份来源的后继不改变基础义务；其余 **24项旧输入pin原样保留**，额外变化仍拒绝，不能自动采样当前磁盘作为期望。

## 六份首次纳入的来源证据

`source_pin_additions` 恰好六项，每项明示 `old=null`、`previously_pinned=false`、原因及 `validation_status=not_run`。
旧报告未固定这些来源，不代表旧来源文件不存在；这里不伪造历史size/SHA，也不把新增pin当已运行证据。

| 首次pin来源 | bytes | SHA256 |
| --- | ---: | --- |
| `utils/q60_constraint_post_create.py` | 15873 | `ba982cfc423ebb052c22af811be621d36e3f41d726fc0a73aec8893b41038808` |
| `utils/q60_native_check.py` | 12201 | `4dc02a5705fc0d66016b648aafdba35ab469bc88aec8998fa95e45621e16ff9c` |
| `utils/q60_check_binding_catalog.py` | 24835 | `c75f9d9b314f70868d49be80e60786631383f12ed88972652a9d35a649a49d1e` |
| `utils/q60_pg_node_tree.py` | 15034 | `444cc007bd8f96a091c95c8ed74c8c7399fe107b2c10d37cce2c14f3643621b2` |
| `utils/q60_sql_expression.py` | 12281 | `2badbeee86e2250ccebb5ebc678ad84e57c2710cb08ca7391847d745621a585d` |
| `utils/q60_expression_columns.py` | 1750 | `9b5a18b6afc46b53c252e96b0d0325dd58701be554ec0872787c17ed75521d8b` |

新增来源仅用作native CHECK链的候选源码证据；没有新增已支持步骤、替换handler名单、运行权威或完整依赖闭包声明。
工具只读取并用Python AST抽取候选源码，不导入这些PG handler，不安装原文见证，不调用业务函数。

## 基础计数与运行结论严格分开

基础仍是767项：752函数、9类型、6视图。原100项基础阻断仍为45 unparsed、25 ACL、13 replacement、13 generated、4 extension。
`counts_scope=historical_creation_policy_v2_base_not_current_graph_or_pg_execution` 明确这些不是当前body/provider图或真实PG的运行统计。
原逐步来源、requires、检查、未决原因和解除条件与v1完全一致；后继graph/effective overlay可以有自己的统计，本报告不据此修改冻结基础。

`current_source_replay_verified=true` 只表示明确来源/selector/候选片段的静态重放通过。
所有步骤仍 `not_run`，`runtime_verified_steps=0`，`runtime_handler_execution_verified=false`，`installable=false`。
`body_requires_graph_complete=false` 和 `new_runtime_dependency_closure_verified=false` 表示本报告没有证明当前完整闭包，并非否定主线程独立闭包结果。
源码存在、pure通过、独立PG测试或主线运行结果均不能自动替代基础767项逐步验收。

## 首轮失败保留与验证边界

主线程提供的首轮完整CLI实际结果：**578 passed, 1 skipped, 1 error in 178.50s**。
原日志 `workspace/tmp/q60-native-check-cli-first.log` 保留，失败是 `Q60_OBLIGATION_INPUT_DRIFT:utils/run_q60_ordered_prefix.py`。
这是v2固定来源与合法后继源码不一致的诊断，不是本片PG通过或失败证明；v3显式固定来源后继，不将旧失败抹成PASS。
本片不运行整套CLI或任何PG；完整CLI执行权留给主线程，必须使用本次freeze后的源码和独立后继日志。

目标验证命令：

```bash
source .venv/bin/activate
python -B -m pytest tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/investment/test_architecture_boundaries.py -q --no-cov -p no:cacheprovider
pyright utils/audit_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_pending_obligations.py
```

纯测试禁网络/PG，覆盖基础逐项义务、四份显式变化、六份新增pin、两版历史快照独立校验、所有当前来源单字节漂移拒绝及真实默认CLI入口。

本片最终文字修正后的实际目标输出：`343 passed in 38.25s`（67纯测试＋276架构）；目标pyright为 `0 errors, 0 warnings, 0 informations`。
历史v1/v2 JSON/README四份原字节独立核验通过；四份本片文件的whitespace检查通过。
这些结果不替代主线程后继完整CLI或PG观察，首轮失败日志仍保留。
