# 冻结 v2 的运行期义务与指定阻断

## 本片证明的范围

`runtime-obligations-v1.json` 是冻结 `creation-policy-v2.json` 的独立、可重算静态报告，
不是执行计划签发、正式安装许可或逐步运行期验收。当前 canonical 入口为
`utils.check_q60_creation_policy`；v1 仅通过 `utils.q60_creation_policy_baseline` 显式回放。
没有旧 v2 模块兼容转发，也不修改任何旧固定 JSON/SQL。

**旧图缺正文依赖边。** 本片仅复算 v2 已声明 requires 的拓扑，不把这等同于完整调用依赖闭包。
在尝试解除任何运行期义务前，必须把正文 calls、关系/类型等依赖明确转为实际 requires，重新核对
cycle、拓扑及真正执行前驱。同名对象存在、来源文件顺序、原图校验成功均不替代此证明。
并行的新 body-order 产物未列入本报告的冻结输入，本片不会自动收养或替其宣称通过。

## 精确数量

| 分类 | 数量 | 当前状态 |
| --- | ---: | --- |
| runtime_obligations_pending | 767 | 每个特定步骤均未在本报告中实际执行或验收 |
| 其中 function | 752 | catalog 与 body_dependencies 两类运行期义务 |
| 其中 type | 9 | catalog 义务，不是函数正文 |
| 其中 view | 6 | catalog 义务，须实际绑定查询/列/依赖 |
| extension 静态阻断 | 4 | 1 条扩展 DDL、2 条排斥约束、1 个 barrier |
| replacement 静态阻断 | 13 | 5 显式 OR REPLACE、2 普通函数 CREATE、6 普通视图 CREATE |
| ACL 静态阻断 | 25 | 原 cross manifest 完整保留，authority_verified=false |
| generated 静态阻断 | 13 | 11 matrix＋2 F2；固定重放与静态扫描不解除运行期阻断 |
| 其它 unparsed 静态阻断 | 45 | 按冻结 v2 保留；本片不重新裁定这 45 项 |
| 静态 unresolved 总数 | 100 | 未清零、未删项、未修改固定策略 |

767 不是“767 个正文问题”；15 个 type/view 必须与 752 个函数区分。
固定策略仍为 6021 步静态顺序成立、767 步运行期义务待验、100 步 unresolved、1 步外部前沿。
本报告的 `runtime_verified_steps=0`，不将其它孤立 PG 回归数字推广成这里每个特定步骤已经完成。

## 逐步记录怎么读

`pending_steps` 完整列出 767 项，每项包含：

- 原 `id/object/object_type/status`、`requires`、真实 source/原 UTF8 byte selector/全源与片段摘要。
- `policy_step_ref`：相对于报告 `policy.path` 指向的冻结 v2，而不是本报告根。
- 原 `before_execution`、`after_execution` 与 `transferred_issues`，保持逐步精确一致。
- `why_pending`、解除前必须完成的操作、逐个检查对应的 `handler_evidence_by_check`。
- `validation_status=not_run`、`runtime_checks_passed=false`、`runtime_execution_authorized=false`。

`handler_source_evidence` 为 25 个候选实现记录实际 Python AST 函数区间、行号、UTF8 byte selector、
大小和 SHA256；整个来源文件另有独立硬 pin。检查脚本只读取这些文件，不导入或调用实库 handler。
**实现函数存在不证明该特定步骤受支持，更不证明已经执行。**

当前函数正文 handler 明确有界：完整 callsite 类型、动态 SQL 或其它未支持语义会 fail closed；
最终标量分支只接受严格 PL/pgSQL 单参数、返回 text 的语法子集。不能把其存在表述为 752 个函数均已支持。
type/view 的候选实现也须逐步实际核对类型、列、owner、ACL、依赖及完整前后像。

每步的解除顺序是：先补完整依赖图并审 cycle/拓扑 → 真 0010/M3/anchor/history 与原根锁 →
原源与实际 completed 前驱 → 独立规范预期和前像 → 适配本步且经负例验证的 handler →
实际原 SQL → 所有立即 post-check → 最后才加入 completed。失败须整根回滚并核对原目录/头/历史/ACL。

## extension 四项

| 步骤 | 真实来源/形态 | 为什么仍阻断 |
| --- | --- | --- |
| a015:p0002 | P1 `CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public` | 未固定扩展版本、成员全集、owner、opclass authority；存在不是准入 |
| a015:p0564 | P1 `model_pricing_snapshots.ex_model_pricing_effective_window` | 依赖扩展的排斥约束，不是第二个扩展 |
| a015:p0584 | P1 `model_budget_accounts.ex_model_budget_accounts_period` | 依赖扩展的排斥约束，不是第三个扩展 |
| barrier:p1-complete | 3372 个 requires 的 P1 汇合点，自身没有 SQL | 扩展前驱未完成，不能捏造 SQL selector 或算成第四个扩展 |

必须独立固定实际 PG16 扩展版本/schema/owner/全部成员及 opclass/运算符/类型依赖，明确正式受控安装
与权限契约，保持原 ACL/lease/ARC 守卫不变。`IF NOT EXISTS` 不允许收养未知扩展。
真实安装、重放、中段失败与整根目录回滚证据仍缺失。

## replacement 十三项

下表保留冻结标签，但不把标签当作旧物理对象已存在的证明。报告保存每个目标的完整同对象操作、
真实原生 CREATE/非 CREATE 分类和 v2 位置，区分原件枚举序与运行拓扑。

| 步骤 | 原 SQL | 直接阻断事实 |
| --- | --- | --- |
| a006:s0007 | CREATE OR REPLACE FUNCTION | 同身份 a000:s1436 创建者在冻结拓扑更晚；仍缺独立旧/新像契约 |
| a025:s0001 | 普通 CREATE FUNCTION | 同身份 a000:s1860 在冻结拓扑更晚，不得假称当前已有旧前像 |
| a025:s0004 | 普通 CREATE FUNCTION | 同身份 a000:s1863 在冻结拓扑更晚，不得擅改 OR REPLACE |
| a086:s0033 | CREATE OR REPLACE FUNCTION | `_guard_bounded_brief_rows_v1` 后继，缺逐字节旧/新像及允许差集 |
| a097:s0031 | CREATE OR REPLACE FUNCTION | 同一 guard 的下一版后继，不能绕过前一版依赖/验后 |
| a113:s0031 | CREATE OR REPLACE FUNCTION | 同一 guard 的再次后继，不能用最新正文覆盖整个来源链 |
| a152:s0001 | 普通 CREATE VIEW | 六个 sealed 视图之一；前置 a151:s0001 是 ALTER，不是 CREATE |
| a152:s0002 | 普通 CREATE VIEW | 前置 a151:s0002 是 ALTER，没有先前 CREATE VIEW 证明 |
| a152:s0003 | 普通 CREATE VIEW | 前置 a151:s0003 是 ALTER，没有先前 CREATE VIEW 证明 |
| a152:s0004 | 普通 CREATE VIEW | 前置 a151:s0004 是 ALTER，没有先前 CREATE VIEW 证明 |
| a152:s0005 | 普通 CREATE VIEW | 前置 a151:s0005 是 ALTER，没有先前 CREATE VIEW 证明 |
| a152:s0006 | 普通 CREATE VIEW | 前置 a151:s0006 是 ALTER，没有先前 CREATE VIEW 证明 |
| a119:s0006 | CREATE OR REPLACE FUNCTION | execute_request_v1 后继，缺完整旧/新像及独立替换验后契约 |

原 collector 在“creates 且该对象已有任何枚举 operation”时增加 replacement；operation 可以只是 ALTER。
因此这些六个视图不能被描述为实际覆盖旧视图。需先在另版图/裁定中区分真正替换、重复声明及创建顺序缺边；
本片不会自动删除任何标签。真正后继还须固定签名、prosrc/proconfig/owner/ACL 与允许差集，保持原 ledger
核心和获批写块保护；普通 CREATE handler 或 ALTER OWNER handler 不是正文替换验收器。

## ACL 与 generated 不清零

`acl_blockers` 原样关联固定 `cross-migration-preconditions-v1.json` 的 25 项原 entry；
缺对象/未封闭集合仍拒绝。存在性回执的 authority=false 不被改成来源证明或最终 ACL 证明。

`generated_blockers` 引用固定 `generated-selectors-v1.json`，真实来源为 11 个 matrix 字段规格与
2 个 F2 字段规格。JSON 规格 selector 与派生 SQL bundle/action selector 分字段保留。
loader 完整重放 13 个 bundle、39 个原字节动作，原 CREATE 正文再经过现有原生 SQL 扫描。
这仍不核实实库列/类型/可空性、不绑定调用点、不执行任何动作，13 项继续 blocked、runtime not_run。

## 独立身份与复算

| 产物 | 字节 | SHA256 |
| --- | ---: | --- |
| creation-policy-v2.json | 12115748 | 8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174 |
| runtime-obligations-v1.json | 4191825 | 5bd4f3354bcd8b342a6d0e6933d74b03ca2dabe56c999c21145d1321ad245357 |

新工具对 28 个输入/候选源码文件各有独立 size/SHA 硬 pin，并从 canonical 策略重算 v2，
而非只读取候选 v2 统计。输出报告自身有独立硬摘要，再与来源重算的规范字节逐一比较。
源或 handler 改动须另行审查并显式封存，不能在运行中自动刷新 pin。

```bash
source .venv/bin/activate
python -m utils.audit_q60_pending_obligations
python -m utils.audit_q60_pending_obligations --print-report
python -m pytest tests/cli/workspace_migrations/test_q60_pending_obligations.py -q
pyright utils/audit_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_pending_obligations.py
python -m pytest tests/investment/test_architecture_boundaries.py -q
```

CLI 只输出或核对静态报告，不写数据库/SQL/旧产物、不调用业务函数、不签发运行许可。

## 本切片实际验证

```text
python -m pytest tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_creation_policy_v2.py tests/investment/test_architecture_boundaries.py -q
313 passed in 44.00s

pyright utils/audit_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_pending_obligations.py
0 errors, 0 warnings, 0 informations
```

313 项为本片 19 项纯单元、canonical v2 当前 18 项纯单元和架构 276 项；不是 PostgreSQL 验收数量。
未运行 PostgreSQL、未调用业务函数、未修改旧固定源或报告输入 pin，未 stage/commit/push。
