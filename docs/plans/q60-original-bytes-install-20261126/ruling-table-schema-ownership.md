# Q60 R1-A：表 schema 归属裁定

## 1. 问题陈述

### 1.1 与任务书、前置文档的差异

本次只做静态裁定，不实施策略或 SQL 变更。阻断真实存在，但应精确表述为“生产者资产未进入 Q60”，而非“仓库没有 schema 定义”。

- 任务书把 6,889 步称为 v3 步数；实际 `docs/plans/q60-formal-20261125/creation-policy-v3.json` 的 `steps` 有 **6,896** 项、`source_pins` 有 **254** 项。6,889 是 v2 基线。v3 的 `v3_injection.excluded` 仍记录 `missing_schema`，其 reason 明确写的是 v2（该 JSON:7186；生成器 `utils/check_q60_creation_policy_v3.py:118–124`）。
- 仓库存在原始创建语句：`docs/plans/shadow-execution-owner-20261114/staged-o08-policy-source.sql:14` 的 `CREATE SCHEMA dayu_o08_policy_source;`。该文件和 `staged-o08-policy-seal.sql` 均未进入 v3 的 `source_pins`、步骤来源及 `source_byte_order`。缺的是装配，不是新写 schema SQL。
- delta 文档 §3.2“阻断 4”（`delta-knowledge-guards-and-tables.md:178`）不能套用到本表：o08 文件:39–44 创建的是 `staged_o08_seal_no_change_v1` / `staged_o08_seal_no_truncate_v1`；`a013:s0001/s0002/s0005/s0006` 则是 platform 表上的 knowledge constraint triggers（v3 JSON:439、443、450、457）。对象和名字均不同。静态枚举 v3 未发现上述两个 o08 触发器或 `_staged_o08_seal_immutable_v1` 的创建 step；不能据此把 `a013:*` 标成 baseline_provided。

以下路径缩写仅用于本文引用：`P` = `docs/plans/q60-formal-20261125/creation-policy-v3.json`；`S` = `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-source.sql`；`T` = 同目录 `staged-o08-policy-seal.sql`；`D` = 本目录 `delta-knowledge-guards-and-tables.md`。

### 1.2 谁创建 schema，表依赖什么

`S:4–11` 要求安装身份满足 `current_user=session_user`、未 SET ROLE、session user 为 superuser；`:13` 创建受限 reviewer role；`:14` 创建 schema，未带 AUTHORIZATION，也没有 schema 的 ALTER OWNER；`:15–16` 随即撤销四类主体的 schema 权限并授予两个角色 USAGE。因此原始创建者是通过上述检查的安装会话有效角色，具体角色名不能从 SQL 推出。

安装辅助代码 `utils/install_shadow_o16_prerequisites.py:104–108` 的 `_O08_ASSETS` 已按 genesis-origin → policy-source → policy-seal 列出这些文件及摘要；`tests/integration/investment/test_b0_staged_o08_policy_seal.py:36–39` 也保留相同资产次序。它们是原始装配来源证据，不是 Q60 已执行证明。

静态读取原字节得到的资产 pin 如下（均为全文件 SHA-256）：

| 资产 | 字节数 | SHA-256 |
| --- | ---: | --- |
| S | 38484 | `110ef7b04d7ed22bdd9fea12fca559a6e7c90e6e3f1d867ce54e59cdf3f83465` |
| T | 11320 | `0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60` |

`T:2–20` 才是表的 CREATE 来源；文件自身无 CREATE SCHEMA。建表需要 schema 先存在，并依赖 `dayu_platform.quant_policy_snapshots` 的复合行类型及其精确唯一键、`quant_artifacts` 的精确唯一键（`:12–19`）。v3 可定位生产者为 `a015:p0011`、`a015:p0185`（`uq_policy_exact`）、`a015:p0004`、`a015:p0105`（`uq_quant_artifact_exact`），这些必须成为显式前驱，实际目录属性仍需实测。

消费方是 `a110:s0010`（`P:4497`），来源 `p09-brief-precedence-publication.sql:207`，实际表读取在 **:241**。其 source selector 为 `[10588,15426)`，asset SHA `018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3`。当前 requires 只有 `a110:s0009` 与外部前沿，没有本表生产者。缺 schema 时执行 CREATE TABLE 的失败预期为 `3F000`（D:172），本次未连库复现。

### 1.3 现有 schema 模板与 owner / ACL 事实

同类模板为 `a100:s0001`（`P:4360`），创建 `dayu_ineligible_identity`，来源 `ineligible-checkpoints.sql:1–3`；selector `[0,232)`，资产 SHA `4f9c8d8d31d677cae08e5e275c7710c7841469f9194a9e5f057ceab7ac7c4c70`。`:4` 的 REVOKE 对应 `a100:s0002`，`:6` 的 USAGE 对应 `a100:s0004`（P:4361、4363）。它示范了“原始 CREATE SCHEMA 切片 + 分离的权限步骤”；不要复制其中与本 schema 无关的 extension 步骤。另一个先例 `a017:s0001`（P:6744）创建 shadow_execution，但其位置倒置另属任务，不在本裁定中移动。

`utils/q60_schema_post_create.py:95–103` 从真实 `current_user` 取得 owner，拒绝该 owner 的全局自定义 schema 默认 ACL；`:139–141` 要求刚创建的 namespace 行为 `nspowner=该有效角色 OID`、`nspacl=null`。没有把 schema owner 固定成 `dayu_platform_function_owner` 的常量。该角色是函数 owner（例如 T:36），不能由此推成 schema owner。

推荐保持 S 的现有语义：

- CREATE 时 owner 为经原始检查的安装有效角色；初始 raw ACL 按现有 handler 为 null。初始有效权限与后续权限必须分开记录，null 不能解释成“无人有权”。
- CREATE 后执行 `S:15`，对 PUBLIC、app、audit、system_executor 撤销 ALL；执行 `S:16`，仅显式授予 function_owner 与 source_reviewer **USAGE**，不授予 CREATE。owner 自有权限、角色继承和 superuser 能力仍需纳入 effective ACL 实测。
- S 没有 ALTER DEFAULT PRIVILEGES。不能自行补默认授权或声称已有默认授权。T 的 RLS、表 ACL 与 schema ACL 是两层不同契约；表没有 ALTER TABLE OWNER，实际 owner 同样要取证。

## 2. 可选方案

### 方案 A：保留命名空间，从原生产者切片新增 schema 和受保护表步骤（推荐）

不要造新 schema 文件，也不要整文件执行 S。S 后续还有 approvals、函数与业务触发器，整文件接入会扩张当前裁定范围。使用它现成的安装身份检查、reviewer role、schema、ACL 五条语句，再使用 T:2–44 的十三条语句，保留表的 RLS、权限和不可变触发器。

以下 ID 是**提议编号**，不是已经生成的策略。静态枚举 v3 最大资产编号为 a152，a153 尚未使用；实施时重新检查冲突，按切片顺序分配 `a153:s0001` 至 `a153:s0018`，禁止重编号旧 ID。所有 selector 均为原文件半开字节区间，不含行尾换行；没有拼接或改写 SQL。

| 提议 step | 来源行 | selector | 操作 |
| --- | --- | --- | --- |
| a153:s0001 | S:4–11 | `[208,532)` | 原始安装身份 DO 检查 |
| a153:s0002 | S:13 | `[534,658)` | CREATE reviewer ROLE |
| a153:s0003 | S:14 | `[659,696)` | CREATE SCHEMA |
| a153:s0004 | S:15 | `[697,821)` | schema REVOKE |
| a153:s0005 | S:16 | `[822,931)` | schema USAGE |
| a153:s0006 | T:2–20 | `[92,1185)` | CREATE TABLE |
| a153:s0007 | T:21 | `[1186,1264)` | ENABLE RLS |
| a153:s0008 | T:22 | `[1265,1342)` | FORCE RLS |
| a153:s0009 | T:23–25 | `[1343,1616)` | CREATE POLICY |
| a153:s0010 | T:26–27 | `[1617,1755)` | 表 REVOKE |
| a153:s0011 | T:28 | `[1756,1851)` | 表 SELECT,INSERT |
| a153:s0012 | T:30–35 | `[1853,2090)` | CREATE 不可变触发函数 |
| a153:s0013 | T:36 | `[2091,2190)` | 函数 ALTER OWNER |
| a153:s0014 | T:37–38 | `[2191,2344)` | 函数 REVOKE |
| a153:s0015 | T:39–40 | `[2345,2536)` | no_change trigger |
| a153:s0016 | T:41–42 | `[2537,2728)` | no_truncate trigger |
| a153:s0017 | T:43 | `[2729,2832)` | no_change ALWAYS |
| a153:s0018 | T:44 | `[2833,2938)` | no_truncate ALWAYS |

例如 schema 切片 SHA 为 `4ebaef2b0efe8bca29969c0d3e71e3ae776c13bbc0c0004c3362414b29113c60`，表切片 SHA 为 `8a78a0ec36459f2b94c8411dc801d570bf2c17289f4971c80944a1f7ce7a1dab`；实施必须逐条重新计算全部切片摘要，不能拿资产摘要替代。

**插入位置：**D §5 的 o08 插入位是早于旧 step 4202 `a110:s0010`（D:195）。静态读取现行 v3，该消费者位于零基索引 **4209**，即第 4210 项；原文的 4202 是 v2/base 编号。将完整十八步链放在现行 `a110:s0009` 之后、`a110:s0010` 之前，各新步骤依赖上一条，第一条依赖真实外部前沿；schema ACL 和表步骤还须显式依赖涉及的既有角色。表 CREATE 增加上述四个表/唯一键生产者依赖。消费方保留原 requires，并加 `a153:s0018`，确保表保护链完整后才进入消费者。

新增 S、T 两个 `source_pins`；新增两个 `source_byte_order` 条目，分别列出前五步、后十三步，按原始偏移升序，复算非重叠与 `source_order_sha256`。现行 v3 七个新增函数步骤和全部旧资产切片均保持原样。

这只关闭 schema 与受保护表的结构供给：**不接入 T:46–178 的 seal writer、业务依赖及旧表授权**，因此不宣称完整 O08 写链可运行。D:176 的 `quant_policy_snapshots` 权限转移 U 留给后续裁定；当前切片不包含该权限变化。`v3_injection.excluded` 只能在新的派生产物中按实际已纳入范围更新，不能把“表已排入”写成“整个 T 文件已安装”。

### 方案 B：把表改挂到已存在的 dayu_platform

采用 v3 已有 dayu_platform 前沿；制作一个新的、明确登记为派生来源的表资产，将 T:2–44 中表及触发器的目标改为 `dayu_platform.seal_receipts_v1`，仍拆为十三条步骤并放在 `a110:s0010` 前。为该派生文件新增一项 pin 和一个 `source_byte_order` 条目。旧 T 保留原件，不借用其摘要冒充改写后字节。

同时必须修改消费方来源 `p09-brief-precedence-publication.sql:241` 的限定名；其 Q60 pin 的资产摘要和各语句引用的 asset_sha256 要全量更新，受影响切片重算。只改表的 CREATE 不改消费方，仍然失败。未来完整 writer 的 T:60、96、159 也写死了原限定名，若继续扩展写链必须同步另行设计。现有测试及安装工具对原 T 的 pin 不是新资产的 pin，不得静默替换。

该方案可消除新增 schema，但改变对象身份、行类型、表依赖和 namespace 隔离；现有授权主体在 dayu_platform 的权限与原专用 schema 的 USAGE 边界不能视为等价。派生 SQL、消费方 body 摘要及其下游完整 pin 闭包都需要重新取证。本方案的最小静态范围仅限上述结构及单个消费文件，不是完整写链迁移。

## 3. 影响面

计数基线是当前 v3 的 6,896 steps / 254 source_pins。“改步骤”按语义字段变化统计；插入引起数组位置变化另列，不混同移动旧步骤。

| 项目 | 方案 A | 方案 B（上述最小静态范围） |
| --- | --- | --- |
| 新增步骤 | 18 | 13 |
| 既有步骤记录修改 | 1：a110:s0010 追加 requires | 27：a110:s0001…s0027 的 asset_sha256 全量刷新，其中 s0010 改 body 切片并追加依赖；其后切片偏移重算 |
| 既有步骤主动重排 / 删除 | 0 / 0 | 0 / 0 |
| 既有 source_pins 修改 | 0 | 1：p09-brief-precedence-publication.sql |
| 新增 source_pins | 2：S、T | 1：派生表资产 |
| 新增 source_byte_order | 2 | 1；另刷新消费资产的证明 |
| 派生后步骤 / pins | **6914 / 256** | **6909 / 255** |
| v3 漂移校验 | 会触发 | 会触发 |

方案 A 不保留“总数必须是 6896”这一错误目标。新列表可连续枚举 0…6913，旧 ID 与相对顺序全部保留；现行索引 4209…6895 的 **2687** 条旧记录均因插入后移 18 位。内部数组引用必须保留其原基线语义或按新格式重建，不能将 `base_step_ref` 当成当前数组序号机械覆盖。重算 requires 的 `order_proof`、计数和新增来源的字节序证明。

两种方案都不能直接改被冻结的 v2 或现行 v3：`utils/check_q60_creation_policy_v3.py:505–507` 固定并独立复算 v2；`:509–556` 只注入七个函数相关步骤、两个守卫 pin，排除表；`:567–580` 对完整候选对象及规范编码逐字段比较，任何上述更改都会返回 `Q60_CREATION_POLICY_V3_DRIFT`。正确实施载体应为**新派生层**，固定当前 v3 实际字节摘要，生成独立新产物和校验器；不能放宽 v3 校验器。本次不创建任何这类文件。

## 4. 推荐项与不推荐理由

**推荐方案 A：复用仓库原始 schema 生产者的五条前导语句及表的十三条保护语句，共十八步，保留原命名空间与既有 pins，显式补齐唯一消费步骤的依赖。**

不推荐方案 B：仅为解决漏装而改业务对象身份会扩张 pin 和函数体变化，并失去专用 namespace 的既有边界；仓库已有正确 CREATE SCHEMA，无需承担这种迁移代价。

也不采用“只补 CREATE SCHEMA + 裸 CREATE TABLE”两步捷径：原 schema USAGE 缺失会让 function_owner 消费失败，且会遗漏原表 RLS、ACL 与两个 ALWAYS 不可变触发器。也不将整个 S/T 文件当一块强行塞入：前者引入 approvals 业务链，后者还修改旧表权限；这些超出当前结构阻断的最小可审计范围。

## 5. 所需新证据

以下全部**需实测或在后续实施阶段重新生成**，本次未执行，不填推测的 owner 名、OID 或 ACL：

1. 真实原锁、同根事务及 F0 / 0010 / I / M3 前沿；安装 current_user/session_user、role setting 和 superuser 属性。确认 reviewer role、schema、表及两个触发器在该前沿的实际存在/缺失；若已存在，拒绝盲目 CREATE，另行核验来源，不加 IF NOT EXISTS 掩盖漂移。
2. CREATE 后的 `pg_namespace` 行、nspowner 对应角色、nspacl；安装者 `pg_default_acl` 的 schema 默认权限。按既有 handler 检查是否存在不支持的默认 ACL、活动 event triggers。执行 REVOKE/GRANT 后再采集 raw/effective ACL、继承关系及各主体 USAGE/CREATE，不能以初始 null ACL 代替终态证据。
3. 表 `pg_class`、复合类型 `pg_type`、PK/FK/唯一键目录行及 OID；精确确认两个 FK 目标，表 owner、relacl、RLS/FORCE RLS、策略表达式、trigger function owner/proacl、两个触发器与 ALWAYS 标志。核验 function_owner 可按租户 SELECT/INSERT、跨租户及更新/删除/截断负例受阻，保护表零写尝试及完整根回滚。
4. 新 DO / ROLE / schema ACL / 复杂表 / policy / trigger 切片的实际 handler 支持与精确目录差量；仅存在 schema handler 不能证明十八步全部可装。特别核验 reviewer role 创建的全局目录差量与事务恢复。
5. 实施时重新核查 a153 编号无碰撞、S/T 全量和逐切片摘要、既有角色生产者 ID、全部 requires 边严格指向更早步骤；为新派生策略独立生成 order_proof、两个 source_byte_order、连续数组与计数证据。方案 B 额外需要重新验证消费资产的 27 条步骤及完整摘要依赖闭包清单，本裁定不把最小范围数字冒充完整迁移总数。
6. 未来若要求完整 O08 业务写链，须另外关闭 approvals/genesis 等生产者、seal writer 和旧对象权限转移 U；本裁定完成后也不将 `installable` / `live_acl_verified` 改为 true。与外部对账文档:240–247 的逐项实测要求一致。

本次仅静态读取仓库、策略 JSON 和原字节并写入本文；未修改代码、测试、SQL、JSON，未跑 pytest，未连接数据库，未执行 git 写操作。
