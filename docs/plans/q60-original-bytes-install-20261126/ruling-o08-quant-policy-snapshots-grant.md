# 任务 C 裁定：o08 对 quant_policy_snapshots 的授权

## 1. 问题陈述

**任务书与仓库存在关键差异：该表已经在本策略的建表集合内。** `creation-policy-v3.json:366` 的 `a015:p0011` 是 `table:dayu_platform.quant_policy_snapshots` 的创建步骤，实际序号为 79（从 1 计数）。因此，不能把本项根因写成“没有本策略内的建表锚点”，也不能据此断言已经发生 `OBJECT_CREATOR_MISSING`。已证实的缺口是 o08 文件及其两条 GRANT 尚未装配；是否属于根前旧对象权限转移，还取决于目标 B0 的实测状态。

本文路径均相对仓库根。`creation-policy-v3.json`、`creation-policy-v2.json` 的完整路径前缀为 `docs/plans/q60-formal-20261125/`。只进行文件读取、JSON 解析和字节摘要核对；未连接数据库、未运行 SQL 或测试。

### 1.1 创建来源及已有锚点

权威原字节来自 `../full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql:170–194`，第 169 行为 `-- P1:11 table ...` 注释。该路径是策略实际登记的跨 worktree 来源，而非用同名目录转储代替原件。

| 项目 | 静态核对结果 |
| --- | --- |
| 创建步骤 | `a015:p0011`；v3 实际 step 79；`requires = [external:original-0010-real-I-and-M3-0009]` |
| 整资产大小 / sha256 | 1412633 字节 / `e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac` |
| 原字节 selector | `[6272,7317)`，含 P1 注释、CREATE TABLE 及尾随空白 |
| 切片 sha256 | `567da0ae1449906bda697ec0972b10c08349b01872436fa9d0587c8c3c24d273` |
| 相关列 | `state`、`row_version`、`sealed_at` 分别在原件第 190、191、193 行 |
| 状态限制 | `static_order_proven`、`validation_status=not_run`、`runtime_execution_authorized=false`；不能据此声称实库已创建 |

真实创建责任在现行策略内由 `a015:p0011` 承担，不是由 o08 的 `seal_receipts_v1` 建表语句承担。数据库 owner 与具体部署责任人需实测/签认；建表原文没有指定 owner，不能把 GRANT 的受让人当作表 owner。

### 1.2 两条完整授权原文及字节

原件 `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql:177–178`：

```sql
GRANT SELECT,INSERT ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
```

所有区间均以文件首字节为 0、右端不含，含分号，不含行尾 LF：

| 原文 | selector | 字节数 | sha256 |
| --- | --- | ---: | --- |
| 第 177 行 | `[11111,11203)` | 92 | `f291db1515c64ebf3766b9d06b7a5fd29756d19bfe394839f36761127e9b2c20` |
| 第 178 行 | `[11204,11319)` | 115 | `0d4565aad5e57223f9783c6ac05096a6dde582c0703624e526d27488f3a0c85f` |
| 两句连续段（含中间 LF） | `[11111,11319)` | 208 | `f63a89903cf1c4ac17489fac77f1fe3226eb0968094a8000c179f69c6a2c807c` |

整文件 11320 字节，sha256 为 `0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60`。这是本次从原件核对出的候选 pin，**不是现行 v3 已登记的 pin**。

两句目标均为 `dayu_platform.quant_policy_snapshots`，受让人均为 `dayu_platform_function_owner`；第一句给予表级 SELECT、INSERT，第二句仅给予三列的 UPDATE，没有 `WITH GRANT OPTION`。两句都不授权给 `seal_receipts_v1`，也不改变表 owner。

v3 的 `source_pins` 中该 o08 路径为 0 项，`source_byte_order` 中也无该键，且无引用此资产的执行 step。未来应登记的键为完整原路径 `docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql`，不能写成只有 basename 的新键。`creation-policy-v3.json:7186` 的 `v3_injection.excluded` 仅以 `missing_schema` 排除 o08；它没有声称 quant 表不存在。生成器对应证据为 `utils/check_q60_creation_policy_v3.py:118–131`。增量规格 §3.2 的旧对象 ACL 要求属于设计义务，不能替代实际 B0 分类。

### 1.3 校验规则与报错原文

静态 DCL 校验在 `utils/check_q60_acl_resolution.py`：

- 第 257–277 行 `_indexes`：从实际语句 `describe(...).creates` 建立 table/function/schema/type/view 创建者索引；并非仅凭 step 的 `object_type=table` 就认为是建表。
- 第 319–330 行：受让角色必须有创建证明，并在当前步之前；第 231–234 行给出 `dayu_platform_function_owner` 的原 0010 F 角色前沿证明形状。
- 第 331–349 行：按 `table:dayu_platform.quant_policy_snapshots` 精确查创建者，筛选实际位置严格早于授权步的候选。没有候选写入 `missing` 的原文是 `OBJECT_CREATOR_MISSING`；有候选却无更早候选则为 `CREATOR_NOT_EARLIER`。它们是结果原因码，不是本次已观测到的运行异常。
- 第 288–301、350–354 行：同一资产字节段必须非重叠且实际步序符合字节顺序，否则 `SOURCE_ORDER_UNPROVEN`，`resolved_acl` 不能成立。

这里没有“把对象加入 U 就能补创建者”的规则。U 是另一层根前/根后目录验收契约：`design.md:127–137` 要求逐对象 before/after、来源及裁定；`dayu/investment/storage/q60_formal/identity.py:202–212` 要求变化身份集合恰好等于 `allowed_updates`，否则 `Q60_CATALOG_UNAPPROVED_TRANSITION`。列入不变外部集合 E 的对象若改变会报 `Q60_CATALOG_EXTERNAL_CHANGED`。第 242–244 行目标差量不符报 `Q60_CATALOG_EXACT_N_U_D_E_MISMATCH`。不能混淆静态创建链与目录 U。

### 1.4 外部旧对象登记的现有形状

已有同类型“显式允许既有对象变化”样例在 `tests/cli/workspace_migrations/test_q60_catalog.py:139–152`：`allowed_updates=(("pg_proc", "change"),)`，由双参考 before/after 形成候选；同时展示 E 与该对象变化不能并存。它是机制样例，不是 quant 表 ACL 已获准的样例。ACL 的 NULL、空数组、grantor、grant option 区分样例在同文件第 246–251 行。

现有序列化契约位于 `identity.py:71–73,123–139`。以下是登记结构示意，尖括号均为待取证占位，**不是可执行产物或猜定目录值**：

```text
allowed_updates = (
  ("pg_class", <采集器给出的表逻辑 identity>),
  ("pg_attribute", <state 的列逻辑 identity>),
  ("pg_attribute", <row_version 的列逻辑 identity>),
  ("pg_attribute", <sealed_at 的列逻辑 identity>),
)  # 仅保留参考实测中确实发生变化的身份

U = [{
  "before": {"catalog": <目录名>, "identity": <完整逻辑身份>, "value": <完整 before 行>},
  "after":  {"catalog": <同一目录>, "identity": <同一身份>, "value": <完整 after 行>}
}, ...]
```

逐字段裁定只允许原 GRANT 解释的 `pg_class.relacl`、三列的 `pg_attribute.attacl` 变化，保留其余字段；记录 raw ACL 的 NULL 状态、数组顺序、grantor、grantee、privilege、grantable，owner/OID/列位置不得顺带改变。完整采集字段及展开规则见 `q60_formal/catalog.py:399–429`；有效 ACL 记录若新增/删除，应按真实采集身份归入 N/removed，不能假装全部是 U。GRANT 已具备的权限也可能不产生变化，因此四个目录身份是检查范围，**不是已确认四项 U**。来源/裁定随发布清单绑定上述两个 selector 与本文，不能伪称 `allowed_updates` 参数本身承载了这些元数据。

如果该表在 B0 缺失而由同根 `a015:p0011` 创建，则根差量将其归入 N，不能仅因授权时已经存在就归入旧对象 U。如果根前已经存在，才进入旧对象裁定分支；同时必须解决现有 CREATE 的执行/经验证排除问题，不能直接重复建表。

## 2. 可选方案

### (a) 按外部既有对象登记 U，保留原 GRANT

以 B0 确实存在该表为前提，按 §1.4 登记精确 before/after，增加两条原字节 DCL step（建议候选名 `o08-grant-select-insert`、`o08-grant-update-columns`，最终 ID 需碰撞检查），新增 o08 资产 pin 与对应字节序键。两步依赖已验证的对象来源、角色前沿，第二步依赖第一步；若另有 o08 原文块，不得与这两个 selector 重叠。

现行静态创建索引不支持仅靠 U 登记外部对象；若真正走外部提供路径，须独立签发精确基线/创建证明契约并处置 `a015:p0011` 的执行状态。已有机制只能作为参考：`utils/q60_f0_provided_order.py:263–282` 将经验证的基线提供对象从执行列表移除并记录。不能删除原创建语句、保留一个虚假的已执行锚点，也不能把表放进要求不变的 E 再修改它的 ACL。

### (b) 补一条本策略内建表步骤

若严格按任务书方案，可新增一条建表 step，复用 p1.sql 的 `[6272,7317)`，增加两条 GRANT step；建表依赖 schema/前沿，授权依赖新建表。p1 的资产 pin 已有，无须新增该资产 pin；但同源创建区间会与 `a015:p0011` 重叠，违反字节序非重叠规则，并导致同名表重复创建。

若移除或替换 `a015:p0011` 才能执行，须迁移所有依赖它的既有 requires 并重算该 p1 的 `source_byte_order` 与拓扑证明；受影响消费者数量需在该具体替换方案确定后逐项重算，不能给猜测值。本方案没有修复收益，因为创建锚点已经存在。

### (c) 拆出原字节段，另列不参与对象校验的授权步骤

把第 177、178 行分别作两条授权 step，其余 o08 字节块截在第一条 GRANT 之前；新增同一个 o08 pin 和字节序键，保持 selector 非重叠且先后有序。但“拆出”不赋予豁免权限：跳过 `_resolve_entry` 的对象证明或目录 N/U/D 验收，需要弱化现有治理契约。仅更名为 grant/控制步骤不能做到合法免检。

### (d) 复用已有创建锚点，逐句装配并保留全部校验（推荐）

新增上述两条原字节 GRANT step，复用 `a015:p0011`，不新增/替换建表。第一步 requires 包含 `a015:p0011` 与真实角色前沿；第二步还依赖第一步。新增一个 o08 source pin 和一个字节序键，登记两条 selector，并在后续 o08 整体装配时纳入该文件完整非重叠顺序证明。两句原文保持不变。

此方案只裁定这两条 DCL，不借此纳入 o08 其余 DDL 或解除其 schema 阻断。若未来 B0 证明该表是根前旧对象，实施前再按 (a) 的严格目录登记及基线提供契约裁定；若由同根创建，按 N 和最终 ACL 验收。任何情形均保留创建链及字段级目录验证。

## 3. 影响面

以下计数仅为本项两条 GRANT 的独立增量，不包含 o08 schema、seal 表、函数、触发器装配。现行 v3 实读为 **6896 步、254 个 source_pins**，本次文档写入不改变这些产物。

| 方案 | 既有步骤的改动/移动 | 新增步骤 | source_pins 增量 | 候选总数及字节序影响 |
| --- | --- | ---: | ---: | --- |
| (a) 外部 U | 至少重新裁定 `a015:p0011` 1 步；其消费者重定向数需在冻结基线投影后清点 | 2 条 GRANT；外部证明载体是否为 step 待契约确定 | +1；既有 pin 修改 0 | 若仅移除这一 CREATE 则 6897 步、255 pins；这只是条件算式，非已证明可行计数。p1 和 o08 字节序均需重新证明 |
| (b) 重复 CREATE 原案 | 既有 0，但发生重叠/重复创建；替换修订则至少动 1 步及全部相关消费者 | 1 CREATE + 2 GRANT | +1；既有 pin 修改 0 | 原案 6899/255，非可接受产物；一换一修订的基础算式 6898/255，需重算 p1 与 o08 字节序 |
| (c) 免检 DCL | 既有 step 0；另须更改校验语义，不能假装无治理影响 | 2 | +1；既有 pin 修改 0 | 6898/255；新增 o08 键；拆块必须避免覆盖两句 |
| (d) 复用锚点 | **既有步骤字段/相对顺序修改 0；既有 pin 修改 0**；作为前驱引用已有 `a015:p0011` 1 步 | 2 | **+1** | **6898/255**；只新增 o08 字节序键，既有 p1 selector/order 不动；新增边和最终拓扑证明需复算 |

“既有步不改”指字段和相对顺序；插入位置之后的数组序号可以平移。新增步骤尚无最终 ID，`ordered_steps` 与 `source_order_sha256` 不能现在伪填。

四种实施方案都会改变独立复算的策略内容。`utils/check_q60_creation_policy_v3.py:567–580` 逐字段并按规范编码比对，直接修改现行 v3 JSON 均会触发 `Q60_CREATION_POLICY_V3_DRIFT`；计数不变也不能规避。应另立版本派生及独立期望，保留冻结 v2 和现行 v3；本裁定不修改生成器。新增 o08 资产不改变原 SQL 摘要，切分只新增 selector/步骤摘要，不会变成两个 source_pins。

## 4. 推荐项与不推荐理由

**推荐 (d)：复用已存在的 `a015:p0011` 创建锚点，以两个受完整校验的原字节 GRANT 步骤装配授权。**

- 不直接选 (a)：目标 B0 尚未实测，不能先把本策略内对象宣称为外部旧对象；而 U 本身不提供静态创建者，且不变 E 与可变 U 不能混用。
- 不选 (b)：已有真实 CREATE，无需重造；重复创建和同源切片重叠可由静态文件直接证明。
- 不选 (c)：字节拆分可采用，但免检不可采用；它绕过的正是需要证明的对象身份与 ACL 边界。

此推荐没有签发安装许可。o08 schema、其余文件写集、外部前沿及目标库实际状态仍须分别关闭，`installable`、`live_acl_verified` 不因此变真。

## 5. 所需新证据

1. **隔离库 B0 是否已有表：需实测。** 在相同迁移锁、相同根、明确实例身份下，保存根前 pg_namespace/pg_class/pg_type/pg_attribute 完整行、OID/复合类型关联及逻辑映射。已有仓库来源或历史转储不能回答当前目标库状态。
2. **创建与治理责任：需签认。** 若 B0 缺失，核实由 `a015:p0011` 本根创建及精确后验；若 B0 已存在，追溯原迁移/基线提供收据，并验证可排除 CREATE 的契约及其消费者依赖。明确部署负责人与数据库 owner，不能由角色命名推断。
3. **ACL 前后像：需实测。** 表 relowner/relacl，三列 attnum/attacl，默认权限、PUBLIC、角色 membership、实际 grantor 与 grantable、有效 SELECT/INSERT 和三列 UPDATE；核对原授权执行角色具有授权能力，区分无变化/实际增权。
4. **独立参考与目标验收：需实测。** 双参考原路径形成同一 N/U/依赖差量及固定期望，再对目标验证；不得用目标 after 自签。确认无未裁定权限、owner、OID、列或依赖变化，保护数据零写、失败整根恢复。
5. **新版本装配证明：待实施后核对。** 最终无冲突 step ID、requires、o08 pin、全部 selector 的覆盖/非重叠/原字节顺序及 order_proof；独立复算严格漂移校验。若最终把两句合并成一个块，须另行重算计数与执行契约，不能沿用本报告两步方案数值。

本次已完成静态来源、实际建表锚点、两句原字节区间/摘要及现有校验规则核对；只新增本文件，未改代码/JSON/SQL，未运行 pytest、未连接数据库、未执行 git 写操作。
