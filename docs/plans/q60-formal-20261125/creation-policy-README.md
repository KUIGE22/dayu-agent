# Q60 创建阶段判据与真实验后证据

本单元只转移 `catalog` 和 `body_dependencies` 的判据，不改固定 v1、ACL 派生清单、
任何 SQL 资产、F0 准入/冻结钉或权限。它不是完整安装器，也没有签发 Q60 安装回执。

## 固定来源与派生结果

| 产物 | SHA-256 |
| --- | --- |
| `install-order-v1.json` | `3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c` |
| `install-order-acl-resolution-v1.json` | `1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a` |
| 新增 `creation-policy-v1.json` | `b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9` |

只读生成/校验器逐份复核来源、selector 和两份固定证明，不连接数据库，不写文件。
派生产物每条保留原问题、原前驱、原件摘要及判定依据，所有实际验收字段仍是 `not_run`。

## 派生链

每层都是独立产物加独立只读校验器，下层通过 `previous_policy` 硬 pin 上层摘要，上层文件永不原地改写。

| 层 | 产物 SHA-256 | 校验器 | 该层改了什么 |
| --- | --- | --- | --- |
| v1 | `b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9` | `utils/check_q60_creation_policy.py` | 见上文全部内容 |
| v2 | `8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174` | `utils/check_q60_creation_policy_v2.py` | 只移除静态 `asset_order`，不清除其它问题 |
| v3 | `9a891a34fdd36bd5034ace9653c40e379bf67628a0cc640141c31942a08de249` | `utils/check_q60_creation_policy_v3.py` | 接入 7 条原字节步骤，见下节 |

v2 的摘要同时被 `utils/audit_q60_pending_obligations.py`、`utils/q60_f0_provided_objects.py`
和 `tests/cli/workspace_migrations/test_q60_f0_provided_objects.py` 硬 pin，因此 v2 不得改动。
v3 的规格来源是 `docs/plans/q60-original-bytes-install-20261126/delta-knowledge-guards-and-tables.md`。

## v3 原文增量层

v3 在 v2 之上只做三件事，规格与参数全部来自上述 delta 文档：

1. **2 个守卫函数登记为独立原字节资产**（照 `a011:s0001` 先例形状）。
   `guard_settlement_knowledge_exact_one_v1()`（step 150）与
   `guard_cost_resolution_knowledge_exact_one_v1()`（step 161），分别紧排在其消费者
   `a013:s0001` / `a013:s0005` 之前。资产取自
   `../full88-knowledge-SQL-performance-and-install-fix-20261024/` 下同名文件，
   `selector = [0, bytes-1)`，去掉末尾换行。
2. **`knowledge_cost_content_preimage_v1` 扩展 `knowledge-functions.sql` 的安装切片。**
   `CREATE FUNCTION` + `ALTER OWNER` + 3 条 `REVOKE`，五段区间互不重叠、按字节升序，
   排在既有首个切片 `a012:s0116` 之前。
3. **5 条 `requires` 边**把消费者指向新 step：`a013:s0001`/`a013:s0002` → settlement 守卫，
   `a013:s0005`/`a013:s0006` → cost resolution 守卫，`a082:s0001` → content preimage 末条。
   边写入后 `order_proof` 由 `utils.check_q60_install_order.validate_order` 重算。

结果：6889 → 6896 步（+7），252 → 254 个 `source_pins`（+2 个守卫资产），
136 → 138 个 `source_byte_order` 键。只有 5 条既有步骤被改动，每条只多一个 `requires` 条目；
既有步骤的相对次序、原 `original_issues`、pins 与许可字段均不变。
计数变化为 `static_order_proven` 6021 → 6025、`runtime_obligations_pending` 767 → 770：
只有各资产的 `CREATE FUNCTION` 那一步携带逐对象运行期义务，`ALTER` 与 `REVOKE` 属静态序。

`installable`、`live_acl_verified`、`runtime_handlers_verified`、`runtime_execution_authorized` 全部保持 false，
所有 step 的 `validation_status` 为 `not_run`。

**两张表没有进入 v3 步序。** `dayu_o08_policy_source.seal_receipts_v1` 与
`dayu_shadow_execution.settlement_delegation_receipts_v1` 的 DDL 文件仍未纳入策略输入，
阻断原因分别以 `missing_schema`、`schema_step_inversion` 记在 `v3_injection.excluded`。
在 delta 文档 §3.2 的四个阻断各有结论之前，它们不会成为安装 step。

- 静态 unresolved：1541 → 1126；415 步改为 `runtime_obligations_pending`，不是 `static_order_proven`。
- 静态 catalog/body_dependencies：0/0；同时强制保留创建后义务 794/772，不能解读为已经核验通过。
- 原 static_order_proven 5347、外部前沿 1、ACL 25、asset_order 1084、unparsed 45、replacement 13、generated 13、extension 4 均不变。
- 创建后必须立即比对源语义、实际 `(classid,objid)`、owner/ACL/签名/正文/config、精确对象差集和依赖。
  OID 不预先预测；不同目录可有相同数值 OID，身份必须包含 classid。
- 任何多/少对象、旧对象变更、缺依赖、缺 handler 或不支持的语义都拒绝，并由原单根事务全部回滚。
  无中途提交、吞错后继续、诊断 bootstrap 或宽松真实 I 准入。

## step 2 的期望错误与修复

原 v1 第2步 `a004:s0008` 及 ACL effective_steps 都是
`[asset_order, body_dependencies, catalog]`；本轮只能移走后两项，故正式入口仍须以
`0A000 / Q60_EXECUTION_STATIC_OR_HANDLER_BLOCKED` 拒绝，不能因 CREATE 成功清除 asset_order。
对应源资产的 `source_byte_order.verified=true` 只是已固定的字节顺序证据：原 ACL 单元只给 grant
解除关联的 asset_order，未给此函数改标记。本轮也明确不扩大该范围。

此前把该步 `static_unresolved` 期望为空，是测试期望过强，不是创建成功后保留原标记的实现缺陷。
修复不是删掉验证，而是拆成两个独立约束：

1. 策略入口显式断言保留 `[asset_order]`，实际拒绝且原目录/真实 I 不变。
2. 独立的验后 handler 测试执行固定原文，仅用于隔离证明守卫行为，绝不冒充按清单推进：
   PL/pgSQL CREATE 能成功，但验后读取缺失依赖即由 PG 抛错，整个根事务回滚。

## 已实际执行的守卫范围

`utils/q60_post_create.py` 是有界的函数 CREATE handler。预期来自固定源，不以实际目录采样反写预期。
创建后查询 pg_proc 的实际 OID、owner、语言、参数/返回类型、正文、proconfig、严格性、波动性、
并行性、成本、默认 ACL 等；对目录前后像要求只有唯一新函数及其依赖，没有其它新对象或旧对象修改。
快照包括表/列/约束/类型/索引/策略/触发器/函数、角色/成员/ACL、依赖、版本头和原权威历史。

PL/pgSQL 的 CREATE 和 pg_depend 都不足以证明正文依赖完整，因此创建后还必须解析原正文并读回实际依赖。
当前可完整证明的正例子集是无外部调用的原生标量转换及其空值/异常处理；
普通调用点的完整类型绑定、动态 SQL、其它控制流或表达式尚无完整 handler，实际返回 0A000，不能误报通过。
TABLE/CONSTRAINT/TYPE/VIEW 等其它 CREATE handler 尚未完成，必须保持缺 handler 拒绝。
所以全包 `installable`、`runtime_handlers_verified`、`runtime_execution_authorized` 仍是 false；
这不是 794/772 项全部已经执行的证据。

真实隔离 PG16 测试走原 0008、正式 M3 0009、原 F0 协议真实 PBFEI/0010，不 stamp、不替换守卫、不执行旧 Job 权限补丁。
原标量 `a000:s1611` 创建后验收通过并实际求值，随后主动回滚；这是 handler 正控制，不是跳过清单前驱安装。
负例和正例均在结束后逐字节比较原目录、0010/0009 头及真实 I，并重新执行严格 M3 准入。

落盘后运行整个测试文件的实际输出：

```text
POST_CREATE_PASS: original a000:s1611; actual class/OID=pg_catalog.pg_proc/17933; exact one new routine; source/body/owner/ACL/config/return/args PASS; no precomputed OID
POST_CREATE_FAIL: original step2; native SQLSTATE=42883 message=Q60_BODY_DEPENDENCY_MISSING:dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json); catalog guard ran before dependency gate; original0010/0009/I restored
POST_CREATE_POLICY: step2 asset_order remains blocked; SQLSTATE=0A000 message=Q60_EXECUTION_STATIC_OR_HANDLER_BLOCKED; zero residual objects
12 passed in 27.33s
```

这里的 42883 是验后守卫在实际 PG 中抛出的错误，不表示原 CREATE 自身失败。
其它负例实际覆盖额外函数/表、少函数、成本/正文漂移、既有 OID 不接管，以及不支持的调用/运算/动态 SQL。
分别断言完整错误文本和 SQLSTATE（55000、42723、0A000），不是只断言“失败”。

## 保留的25项 ACL 缺口

这25条全部已经解析成功；不是解析器覆盖问题。完整签名、源字节范围、摘要和候选创建者
仍在固定 ACL 产物 `entries` 中，以下逐项列出不能放行的原因。

| 步骤 | 原因 |
| --- | --- |
| `a010:s0015` | provider_bill_pending_preimage_v1 创建未入所选闭包。 |
| `a010:s0016` | provider_bill_availability_preimage_v1 创建未入所选闭包。 |
| `a010:s0017` | provider_bill_match_preimage_v1 创建未入所选闭包。 |
| `a010:s0018` | provider_operation_identity_preimage_v1 创建未入所选闭包。 |
| `a010:s0020` | guard_provider_bill_chain_relations_v1 创建未入所选闭包。 |
| `a010:s0021` | guard_security_denial_shape_v1 创建未入所选闭包。 |
| `a028:s0002` | dayu_shadow_execution schema 创建 a017:s0001 晚于本授权。 |
| `a105:s0021` | system helper、economic uuid/hash、retained-json 与 timestamp codec 的创建均晚于本授权。 |
| `a108:s0003` | _read_brief_scalar_threshold_observations_v2 来自未形式化的动态 DO。 |
| `a110:s0009` | dayu_p09_brief_registry_reviewer 角色创建晚于本授权。 |
| `a110:s0014` | 同一 reviewer 角色创建晚于本授权。 |
| `a110:s0025` | 同一 reviewer 角色创建晚于本授权。 |
| `a114:s0008` | system helper 创建 a134:s0001 晚于本授权。 |
| `a120:s0002` | dayu_shadow_execution schema 创建 a017:s0001 晚于本授权。 |
| `a120:s0003` | _authorize_human_action_v1 创建 a099:s0001 晚于本授权。 |
| `a123:s0003` | dayu_shadow_execution schema 创建 a017:s0001 晚于本授权。 |
| `a127:s0003` | dayu_shadow_execution schema 创建 a017:s0001 晚于本授权。 |
| `a132:s0004` | uuid_generate_v5 的 extension 成员身份/版本闭包尚未固定。 |
| `a132:s0005` | system helper 与 retained-json codec 的创建晚于本授权。 |
| `a151:s0008` | 六张 sealed 证据表创建 a152:s0001–s0006 晚于本授权。 |
| `a151:s0012` | 同六张 sealed 证据表创建晚于本授权。 |
| `a023:s0031` | dayu_shadow_execution 的 ALL FUNCTIONS 目标集合尚未封闭。 |
| `a042:s0003` | _materialize_buy_owner_checkpoint_v1 来自未形式化的动态 DO。 |
| `a028:s0006` | record_human_decision_action_v1 创建 a099:s0010 晚于本授权。 |
| `a122:s0044` | dayu_fill_control 的 ALL FUNCTIONS 目标集合尚未封闭。 |

提供方与补证路径仍见 `acl-resolution-README.md`：安装顺序/闭包维护者、对应 SQL 维护者与 extension owner，
不需要生产凭据，也不能放宽 ACL。`live_acl_verified=false` 的直接含义是整套原 DCL 还没有实际执行并逐项读回有效权限。
解析已达 2062/2062；上述25个静态缺口必须先补，再在真实库读回，不能靠解析或创建阶段默认 ACL 将它置 true。

## 复跑

```sh
source .venv/bin/activate
python -m utils.check_q60_creation_policy
python -m utils.check_q60_creation_policy_v3
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_post_create_policy.py -q -s --tb=short --timeout=90
python -m pytest tests/cli/workspace_migrations/test_q60_creation_policy.py tests/cli/workspace_migrations/test_q60_creation_policy_v3.py tests/cli/workspace_migrations/test_q60_acl_resolution.py tests/cli/workspace_migrations/test_q60_install_order.py tests/investment/test_architecture_boundaries.py -q --tb=short
pyright utils/q60_post_create.py utils/check_q60_creation_policy.py utils/check_q60_creation_policy_v3.py tests/integration/investment/test_b0_q60_post_create_policy.py tests/cli/workspace_migrations/test_q60_creation_policy.py tests/cli/workspace_migrations/test_q60_creation_policy_v3.py
git diff --check
```
