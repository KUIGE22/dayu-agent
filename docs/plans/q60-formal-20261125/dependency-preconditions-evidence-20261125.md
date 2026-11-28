# Q60 前置依赖与连续前缀证据

## 验收边界

本切片选择 owner 允许的方案 (b)：显式登记外部前置并在原 ACL 执行入口读回存在性。
**Q60 不是自封闭安装，installable=false。** 存在性不是正式迁移 authority，也不是最终 ACL 证明。
25 项 ACL unresolved 全部保留，没有放宽 `CREATOR_NOT_EARLIER`，没有跳过原 DCL 或修改固定 SQL。

直接证据纠正两处来源认识：

- `sealed_*` 六个对象是视图，不是缺少定义的表。固定清单的 `a152:s0001..0006` 已包含原 CREATE VIEW，
  但两项 `a151:s0008`、`a151:s0012` ACL 早于创建步；登记为必须另版修订图，不伪装成外部迁移。
- 成本源 `cost-provider-functions.sql` 全文件已被固定，但生成器的 prefix/guard 选择没有纳入相关 CREATE。
  六个相关原函数 CREATE（含 `guard_security_denial_shape_v1`）均单独登记原字节 selector 与摘要。
  `staged-o31-provider-billing-conflict.sql` 校验这些前驱，不能把它说成这些函数的创建提供方。

25 项原 ACL 缺口的未证目标引用分为：26 项已有后置创建者、6 项被排除的成本 CREATE、
3 项尚需证明 DO/extension 创建链、2 项未封闭 wildcard 集合。这里统计目标引用，不冒称独立步骤数量。
外部正式安装器/authority 证据尚未补齐，清单中的 `external_installer_authority` 保持 null。

## 新产物身份

| 产物 | 字节 | SHA-256 |
| --- | ---: | --- |
| cross-migration-preconditions-v1.json | 32516 | 64667d1ece84e37bbeeb865f25e868ad748bc192eafe566f7cd31b06f58b80a4 |
| creation-policy-v2.json | 12115748 | 8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174 |
| generated-selectors-v1.json | 30728 | c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c |

跨迁移清单在执行入口有独立硬摘要，并从固定 base/ACL proof 重新计算，不采用候选数据作为期望。
原 `install-order-v1.json`、`install-order-acl-resolution-v1.json`、`creation-policy-v1.json`
摘要仍分别为 `3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c`、
`1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a`、
`b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9`。
本切片没有修改这些旧固定字节，也没有 stage/commit/push 或执行旧 Job 权限补丁。

## 已实际执行的跨迁移检查

命令：

```bash
source .venv/bin/activate
python -m utils.check_q60_cross_migration
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_cross_migration.py tests/integration/investment/test_b0_q60_acl_post_create.py -q --timeout=120
```

实际输出：

```text
Q60_CROSS_MIGRATION: unresolved_acl=25 retained; self_contained=false; installable=false; no SQL/database
63 passed in 117.79s
```

日志：`workspace/tmp/q60-cross-migration-frozen-final.log`。
包含 9 条新测试和原 ACL 文件 54 条测试（含原 AST 变异测试）。八条缺前置原文分别是
`a010:s0015/0016/0017/0018/0020/0021`、`a151:s0008/0012`，都直接经过 `execute_verified_acl`。
拒绝为真实 `55000 / Q60_CROSS_MIGRATION_PRECONDITION_MISSING:<step>:<identity>`，
事件观察断言原 DCL 从未发送，先行哨兵表随整根回滚；完整目录、TOAST、权限、历史与 anchor 字节恢复。
第九条使用隔离新表正控制，只验证原 GRANT 精确转移和空的外部证据列表，不冒充正式提供方安装。
实际存在性回执保留 `authority_verified=false`、`unresolved_retained=true`，不会丢弃后伪称已闭合。

## asset_order 裁定及真实连续前缀

v2 仅移除静态 asset_order，requires 图和拓扑校验保留，逐步执行还必须核对同根 completed。
静态 unresolved **1126→100**；剩余 `unparsed=45, acl=25, replacement=13, generated=13, extension=4`。
静态顺序成立 6021 步、运行期义务待验 767 步、外部证据步骤 1 步，不把 not_run 改成 ran。

```bash
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_ordered_prefix.py -q -s --timeout=120
```

实际输出：`1 passed in 15.67s`，日志 `workspace/tmp/q60-v2-strict-prefix-final.log`。
真正的 0008→私有0009→原 PBFEI/0010 起库，没有 stamp、诊断 bootstrap 或伪造 I。
连续执行第 1 步严格 I/M3 准入后，在第 2 步 `a004:s0008` 停止：

```text
created=1 passed=0 passed_steps=1
SQLSTATE=42883
native_message=Q60_BODY_DEPENDENCY_MISSING:dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json)
message=Q60_ORDER_EDGE_MISSING:dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json)
root_rollback_exact=true retained_objects=0
baseline_catalog_sha256=restored_catalog_sha256=2841f60905c768d59f63e6c01ee7f59d43b57a915a678a4d3dc3f2b75fbc9b22
```

这里 CREATE 成功不等于正文绑定通过。固定 v1 中该提供函数位于后续 `a000:s1383`；
不能跳过第 2 步回到旧创建子图的 ordinal 1438 凑数，必须在新图版本中修复前驱闭包并重新验收。

## 生成与未解析控制流的剩余边界

13 个生成单元已固定两类规格来源：11 个 matrix 字段数组、2 个 F2 字段数组。
JSON 原规格 selector 与派生 SQL bundle selector 分开；生成器整文件独立固定，
13 个 bundle/39 个原动作共 92870 字节复算匹配原 step SHA。
生成 SQL 的语法/字节重放不是实际对象绑定证明；连续前缀未到这些步骤，运行期仍未验。
显式使用 `audit_q60_function_bodies --generated-manifest docs/plans/q60-formal-20261125/generated-selectors-v1.json`
后，13 项缺少 source selector 降到 0；1520 个逻辑步骤对应 1546 个原 SQL 动作，
CREATE 759→772、SQL 正文 53→66、PL 正文 706 不变。13 个新正文实际进入原生 SQL 扫描，
而非只识别 CREATE 外壳；82 项离线 PL 绑定缺口保持，不把语法检查当作真实绑定或只读证明。

`audit_q60_unparsed_surgery` 对 22 个 install 加三个特殊 DO 建立原生源码模型；
它明确报告 `runtime_handlers_implemented=0`，不能将模型当作目录手术已实跑。
45 个 unparsed 保留，需在具体处理器、正式前驱和真实 PG 验后齐备后另行消化。

`test_b0_q60_unparsed_control.py` 完整文件主线程实跑 `43 passed in 60.41s`，
日志 `workspace/tmp/q60-control-final-main.log`。这是 13 个原文 CREATE ROLE 的正反验后、
裸 SELECT 的原件正反、一个 incident DO 原件正反及缺前驱/错误属性/扩展手术阻断等测试，
不是 43 个正式安装步骤成功。四个 verify 中仅一个具有真实正控制，其余三个仍仅有闭包缺失拒绝证据。
ack_owner 在真实 M3 已有同名角色时以 42501 阻断，不收养既有身份。
七项角色属性和成员关系均核对，错误源或实际目录属性漂移拒绝，完整根回滚仍精确。

源码分类进一步表明：14 条 CREATE 是 13 个角色加一个 uuid-ossp 扩展；
25 个特殊 DO 包含 14 个仅断言语法块、5 个原正文替换、3 个函数派生、2 个触发器新增批次和一个重挂批次。
`source_locks` 不是单纯加锁；实际有 CREATE TRIGGER/ENABLE ALWAYS。
不能根据标签把块当作纯断言，也不能把 22 个 install 都说成直接 UPDATE pg_proc（实查为 0）。
11 个修改块的运行期处理器和完整 expected 目录行尚未完成，不签发成功或解除 unresolved。

顺序运行期与连续前缀的完整组合：

```bash
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_order_runtime.py tests/integration/investment/test_b0_q60_ordered_prefix.py -q --timeout=120
# 7 passed in 35.18s
```

包含真正删除前驱检查调用的内存 AST 变异：原负例 childexit1、DID NOT RAISE，磁盘源码不变。

静态末验命令与实际输出：

```bash
python -m pytest tests/cli/workspace_migrations/test_q60_cross_migration.py tests/cli/workspace_migrations/test_q60_generated_selectors.py tests/cli/workspace_migrations/test_q60_creation_policy_v2.py tests/investment/test_architecture_boundaries.py -q
# 340 passed in 21.15s
```

该组合含架构硬约束原 276 项，不能将其数量作为正式 Q60 安装通过的替代。

最后加入函数正文盘点与目录手术模型测试后的完整静态组合：

```bash
python -m pytest tests/cli/workspace_migrations/test_q60_cross_migration.py tests/cli/workspace_migrations/test_q60_generated_selectors.py tests/cli/workspace_migrations/test_q60_creation_policy_v2.py tests/cli/workspace_migrations/test_q60_unparsed_surgery.py tests/cli/workspace_migrations/test_q60_function_bodies.py tests/investment/test_architecture_boundaries.py -q
# 386 passed in 34.66s
```

日志 `workspace/tmp/q60-final-static-and-architecture.log`，其中五个辅助文件分别为
9、38、17、12、34 项，另有原架构 276 项；不是新增 386 条业务验收。
本切片 19 个受影响 Python 文件的目标 pyright 为 `0 errors, 0 warnings, 0 informations`，
`git diff --check` 退出码为 0。跨迁移前检的独立只读复核结果为 H/M/L=0/0/0，
该结论仅针对这个有界前检切片，不表示 100 项安装未决问题已消失。
