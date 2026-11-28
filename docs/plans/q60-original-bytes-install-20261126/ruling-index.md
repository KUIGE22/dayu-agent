# Q60 两张表的四个阻断：裁定索引

日期：2026-11-27。本索引汇总四份裁定文档的推荐方案与影响面，并记录四者之间的依赖与一处计数冲突。
索引本身不签发安装许可，不改 `installable` / `live_acl_verified`，不动 `creation-policy-v2.json` / `creation-policy-v3.json`。

## 计数基线

当前 v3 实读：**6,896 steps / 254 source_pins / 138 个 `source_byte_order` 键**，
`static_order_proven` 6025、`runtime_obligations_pending` 770、unresolved 100。

**编号口径警告**：`delta-knowledge-guards-and-tables.md` 引用的 step 150/154/160/167、4202、3503 是
v2/base 编号。v3 在 step 70 附近注入了 7 步，同一对象在 v3 中的实际位置分别是
**152/156/163/170、4210、3511**。任何后续实施必须写明用哪套编号，否则会误伤相邻步骤。

## 四个阻断与推荐方案

| # | 阻断 | 裁定文档 | 推荐方案 | 动到既有步骤 | 新增步骤 | pins 增量 | 不推荐的理由 |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| 1 | `dayu_o08_policy_source` schema 在策略中不存在 | `ruling-table-schema-ownership.md` | 保留命名空间，从原生产者切片新增 5 条 schema 前导 + 13 条表保护语句，共 18 步（提议 `a153:s0001`–`s0018`） | 1（`a110:s0010` 追加 requires） | 18 | +2（S、T） | 改挂 `dayu_platform` 会改对象身份并波及 27 条消费切片；只补 schema+裸建表会丢 RLS/ACL/触发器；整文件执行会引入 approvals 业务链 |
| 2 | `a017:s0001`（schema）在 6457，消费者 `a029:s0001` 在 3511 | `ruling-step-inversion-a017-a029.md` | 保留原阶段前驱，给 65 条早期候选补 schema 与 PUBLIC REVOKE 依赖，再稳定拓扑后移（方案 d） | 65 条定义改动、2,949 条位置变动 | 0 | 0 | 单改排序跨不过真实 requires；新增重复 CREATE 造成同源切片重叠；仓库无人工排序表可改 |
| 3 | o08 第 177–178 行授权指向既有表 `dayu_platform.quant_policy_snapshots` | `ruling-o08-quant-policy-snapshots-grant.md` | 复用已有创建锚点 `a015:p0011`（v3 step 79），以两条受完整校验的原字节 GRANT 步骤装配（方案 d） | 0 | 2 | +1 | 先登记为外部旧对象等于把本策略内对象冒称外部；重复建表与既有 CREATE 冲突；免检 DCL 绕开的正是待证明的 ACL 边界 |
| 4 | 表 DDL 内联 ALWAYS 触发器与 `a013:*` 重复 | `ruling-always-triggers-vs-a013.md` | 撤销"同名同表重复"判断，两份原字节各自保留，当前不作去重（方案 e） | 0 | 0 | 0 | 删 a013 会拆掉不同表上的资金链守卫；剥离重排为不存在的冲突增加装配复杂度；改写违反原字节承诺 |

## 四份裁定的核心事实

- **阻断 1**：仓库内有正确的 schema 生产者（含安装身份检查与 reviewer role），只是没进策略；
  v3 最大资产编号为 a152，`a153` 未被占用。
- **阻断 2**：真正的约束是"生产者先于消费者"，不是"schema 必须前移"。`a029:s0001` 对
  `dayu_shadow_execution.settlement_delegation_receipts_v1` 的引用是 plpgsql 函数体内的运行时引用
  （`brief-pending-checkpoint-observation.sql:108` 用 `to_regclass(...) IS NOT NULL` 判空，153/182/204 行是函数调用），
  安装期不解析，所以后移消费者优于强行前移 schema。
- **阻断 3**：`dayu_platform.quant_policy_snapshots` 已有建表步骤 `a015:p0011`（v3 step 79），
  不存在"外部既有对象"问题，只差把两条 GRANT 作为步装配。
- **阻断 4**：`a013` 四个触发器是 `ct_settlement_knowledge_exact_one` 等，挂在
  `shadow_settlement_obligation_events` / `settlement_knowledge_commits` /
  `model_invocation_cost_resolutions` / `cost_resolution_knowledge_commits` 上；
  两张新表内联的是 `staged_o08_seal_no_change_v1` 等，挂在新表上。**表不同、名不同，无冲突**。
  `check_q60_install_order.py:261–269` 按"表名+触发器名"识别对象，`:498–508` 对重复定义只标 `replacement`，不做自动去重。

## 阻断之间的依赖

1. **1 → 3**：两者共用同一个原文件。阻断 1 的方案明确不含 T:177–178 的旧表授权，缺口留给阻断 3；
   装配顺序上 GRANT 步必须晚于 `a015:p0011` 与 seal 表步骤。
2. **1 → 4**：阻断 1 的 13 条表保护语句里就包含两个 ALWAYS 触发器，阻断 4 的"保留原字节、不去重"是它成立的前提。
3. **2 → 4**：o15 表块同样内含两个 ALWAYS 触发器，结论与阻断 1 一致。
4. **1 与 2 互相独立**：分别落在两个不同 schema，无共享前驱。
5. **阻断 3 不阻塞任何其它阻断**，但它必须在阻断 1 的表步骤之后排位。

## 一处计数冲突（实施前必须消解）

阻断 1 新增 pin **S、T**，阻断 3 新增 pin **+1**。T 就是阻断 3 里那两个 GRANT 所在的同一个文件
`staged-o08-policy-seal.sql`。四份文档各自独立核算，**两个 +1 不能直接相加**：

- 若按阻断 1 的方案 A 先登记 T 的 pin，阻断 3 的两条 GRANT 只是 T 文件内另两个字节区间，
  `source_byte_order` 增加键、pin 不增加；
- 若阻断 1 只登记到 T:44，阻断 3 再从 T:177–178 取字节，则必须确认两条 `source_byte_order`
  记录对同一来源路径的键不重复。

四份文档给出的合计（6896+18−0、6898、6909、6914 等）都是各自独立前提下的算式，**不是可相加的总额**。
正式派生策略时须统一按来源路径归并 `source_pins`，再重算 `ordered_steps` 与 `source_order_sha256`。

## 共同结论

四个阻断的推荐方案都要求：

- 不原地修改冻结的 v2，也不允许直接覆盖现行 v3（`utils/check_q60_creation_policy_v3.py:567–580`
  逐字段并按规范编码比对，任何改动均抛 `Q60_CREATION_POLICY_V3_DRIFT`）；
- 以 v3 为前层新建派生载体与独立校验器，重新签发 `order_proof`；
- 全部 owner / raw·effective ACL / OID / 目录行 / 首次失败语句一律"需实测"，本批裁定不含任何实测值；
- 不改变 `installable` 与 `live_acl_verified`。

## 实施进展（v4 → v5）

四份裁定的推荐方案已实施为 v4，随后补齐了 o15 表块缺口：

| 层 | 产物 | steps | pins | byte_order | 说明 |
| --- | --- | ---: | ---: | ---: | --- |
| v4 | `utils/check_q60_creation_policy_v4.py` + `creation-policy-v4.json` | 6,916 | 256 | 140 | 阻断 1 的 18 步（`a153:s0001`–`s0018`）+ 阻断 3 的 2 条授权（`s0019`–`s0020`）+ 阻断 2 的 65 条补边与重排；阻断 4 不变更 |
| v5 | `utils/check_q60_creation_policy_v5.py` + `creation-policy-v5.json` | 6,926 | 257 | 141 | 新增 o15 表块 T1…T10（`a154:s0001`–`s0010`，来源 `staged-o15-settlement-delegation.sql:2–36`），18 条新边 |

v5 位置：`a017:s0016/s0017` = 6485/6486，T1…T10 = 6487…6496，消费者 `a029:s0001` = 6497。
两个新表在 v5 中都已进入步序；`installable` 与 `live_acl_verified` 仍为 `false`。

**o15 表块裁定**见 `ruling-o15-table-assembly.md`。它修正了裁定 B 的一个口径：消费者 `a029:s0001`
在 v4 的 6160 处早于 `_immutable_request_v1` 的 owner 完成步（6493），而表块的两个触发器要求该函数；
因此表块进入后必须把消费者稳定后移。裁定 B 文档中的 6137/6140 是注入前的单独推演值，不能用作 v4/v5 位置。

**仍未闭合**：`delegate_settlement_continuation_v1`（`staged-o15-settlement-delegation.sql:38–180`）、
O08 seal writer、approvals/genesis 生产者、`knowledge-required-column-privileges.sql` 与两条
`RESTRICTIVE` 策略。v4/v5 也都没有改动 `installable` / `live_acl_verified`。

## 边界

- 本批四份裁定只关闭"两张表能否排入步序"的结构问题，不关闭完整 O08/O15 写链：
  seal writer、delegate 函数、approvals/genesis 生产者、`knowledge-required-column-privileges.sql`
  与两条 `RESTRICTIVE` 策略仍在本批范围外。
- 阻断 2 的 65 条补边与 2,949 条位置变动来自只读 JSON 的内存拓扑演算，不是仓库门禁结果，
  正式实施必须由 `utils/check_q60_install_order.py` 重算。
