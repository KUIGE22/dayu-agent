# 待裁定清单（2026-11-24）

- 用途：把分散在四个文件里的待决项收成一页，供 owner 逐项勾选
- 依据：`HANDOFF-TO-CODEX.md`、`q32-...-r2.md`、`g1-...-r1.md`、`g2-...-r1.md`、`preal-definition-r2.md`、`preal-install-sql-decisions-r1.md`
- 责任方：owner 本人兼任 G1 / G2 / G3（2026-11-24 确认）
- **本文件不构成任何裁定。** 勾选后仍需回填到对应文件，才算生效

---

## 当前技术状态（2026-11-24，已实测）

技术侧能做的验证已基本完成。**剩余待决项全部是 owner 裁定，不是技术工作。**

| 项 | 状态 | 证据 |
|---|---|---|
| shadow 实例安装 | ✅ `committed 53 baseline, 45 predecessor and 7 P-REAL assets` | `preal-first-shadow-deployment.Pxxu5r/install.log` |
| 账本登记 | ✅ `disposition: INSERTED`，`ledger_rows=1` | 同上，`REGISTRATION-RECORD.md` |
| P-REAL-core P1–P22 | ✅ **22/22 成立**（P22 为实测后增补） | `PREAL-CORE-VERIFICATION-RECORD.md` |
| 完整恢复成功路径 | ✅ snapshot/lock 均返回 12 字段一致的一行 | 同上 §0 |
| 事件重放 / 消费四写 / 跨连接恢复 | ✅ 全部通过，含事务契约冲突的实证 | `PREAL-CORE-VERIFICATION-RECORD.md` §0.3、§0.4 |
| G1 / G2 合同条款 | ❌ 全部未裁定 | 本文件第 2 层 |
| Q32 五问 | ❌ 全部未裁定 | 本文件第 1 层 |
| G3 签收 | ❌ 未签 | 本文件第 4 层 |

> **这意味着：继续推进的唯一路径是逐项裁定。** 再多的技术验证也不会改变门的状态——门需要签字，不是需要更多证据。

---

## 第 0 层：先回答这三项，否则后面全部空转

### A. 首次正式部署是否授权

- [x] **授权，近期执行 —— owner 于 2026-11-24 确认，范围含部署与签发**
- [ ] ~~不授权~~

**为什么排第一：** 三门现在共同锚定在"首次正式部署"这一个事件上。不部署，G1 的起点、G2 的闭包边界、G3 的部署身份**同时不存在**。

**代价：** 真实环境变更，须满足 D6（独立容器）与 D7（scram、端口不映射宿主）。

授权覆盖部署与签发动作。六项基础配置见下文。启动、首次账本写入和三门关闭分别使用各自的批准输入和实测证据。

---

### B. G1 的自证闭环，接受还是不接受

- [ ] **接受**：G1 关闭后只能证明"实现符合合同"，不能证明"合同抓住了真实信任边界"
- [ ] **不接受**：G1 无法以"首次定义"形式关闭，需另寻外部参照

**为什么必须先答：** 不接受的话，G1 那 12 条断言、D1/D4/D6、X1/X3 全都白写。

**这是本轮重划最实质的代价。** 原设计里"合格"由历史记录定义；现在没有历史记录，只能由合同定义，再用自己的实现去验证——闭环。

---

### C. G2 的诚实性上限，接受还是不接受

- [ ] **接受**：G2 只能证明"范围与格式正确"，不能证明"闭包完整"
- [ ] **不接受**：G2 无法以"首次定义"形式关闭

**为什么必须先答：** 原设计靠"原历史 owner 为完整性背书"，该角色不存在。重划后只能把范围锚定到部署起点，而锚定不解决"导出方少给中间项"的问题。

**已给出的补偿：** P15（两次独立导出逐字节比对）能发现不一致行为，但**不能证明完整**。

---

## 第 1 层：Q32 接线（五问，决定能否首写）

| # | 问题 | 已有推荐 | 若选错 |
|---|---|---|---|
| Q1 | owner 身份如何建立 | **已定（2026-11-24）：`SECURITY DEFINER` 导入函数**，见 `q32-...-r3.md` §3。无人以 owner 登录，P11 不动 | —— |
| Q2 | 已认证 F 与 `expected_host` 从哪来 | G1 relay 交付时一并提供 | 来源证明退化为自证 |
| Q3 | `app.tenant_id` 由谁设置 | 宿主在事务开头 `SET LOCAL`；函数内按 `::uuid` 校验（**修正 r2 的文本比较**） | 租户校验退化为自证 |
| Q4 | 21 列授权何时授予、谁执行 GRANT/REVOKE | **已消失**。不再有列级 GRANT，写权限只能经导入函数行使 | —— |
| Q5 | 谁负责提交、确认丢失如何重试 | 调用方持有并提交，以 `REPLAYED` 为幂等证据 | `INSERTED` 被误当成功，回滚后丢数据 |

**Q1 与 Q4 已由 r3 方案一并解决。** 剩余 Q2、Q3、Q5 仍待裁定。

**r3 方案曾被排除的两条路径，记录在案以免重走：**

- 长期 GRANT 给 `dayu_platform_app` —— **不成立**。21 列含三个状态列，DB 侧触发器只校验哈希自洽，不校验前置；永久授权等于允许为任意 invocation 写任意状态
- 连接池以 owner 登录 / 宿主 `SET LOCAL ROLE` —— 分别违反 P11 与隔离边界

---

## 第 2 层：G1 / G2 合同细节

### G1

| 编号 | 问题 | 已有推荐 |
|---|---|---|
| D1 | "合格会话"的判据 | **已定（2026-11-24）**：会话身份 + 帧级证据（四条），见 `g1-...-r1.md` §4.0 |
| D4 | F 的来源证明链 | 必须与 G2 D1 同一套定义 |
| D6 | 撤销与失效 | 无 |
| X1 | 锚点如何固定 | 用 `install_ledger.registered_at` |
| X2 | 同 B 项 | —— |
| X3 | 部署到首次交付之间写入的字节如何处置 | 标记 `PRE_ANCHOR` 且不纳入 G1 |

### G2

| 编号 | 问题 | 已有推荐 |
|---|---|---|
| D1 | manifest 字节格式 | **已定（2026-11-24）**：定长大端二进制；摘要不覆盖 trailer；禁止嵌套变长。见 `g2-...-r1.md` §4.4 |
| D2 | 闭包定义（祖先含义、终止条件、DAG 与否） | 范围改为锚点起 |
| D3 | `role` 枚举闭集 | **已定（2026-11-24）**：复用 `OriginRole` 八值，禁止 `HISTORY_CLOSURE` 自指 |
| D6 | 一次性与可重复性 | 多次导出必须逐字节相同 |
| D7 | 超限时拒绝还是分片 | 拒绝 |
| D8 | 错误语义 | 越权与不存在不可区分 |
| Y1 | 部署前是否存在需纳入的历史 | 确认不存在 |
| Y2 | 多实例各自锚定还是全局单锚点 | 每实例独立锚定 |
| Y3 | 同 C 项 | —— |

**注意 D1 与 G1 的 D4 必须是同一套定义**，否则同一批 F 会有两份互不兼容的 provenance。

---

## 第 3 层：P-REAL 安装（签发前必须定值）

| 编号 | 项 | 已有推荐 |
|---|---|---|
| I16 | 单租户 vs 多租户 | 一库多 tenant（6 处改动） |
| I17 | 保留六函数摘要钉死 | 保留 |
| I18–I21 | 保留三条触发器断言与三条权限断言 | 全部保留 |
| I22 | 密码处理 | 安装时 `PASSWORD NULL`，凭据另行注入 |
| I23 | profile 字面量 | `DAYU_PRODUCTION_V1`，模式约束而非等值 |
| I24 | 错误前缀 | `PREAL_*`，同一次改动内同步改调用方 |
| I25 | `workspace_scope` / `database_slot` | 确定性 SHA-256 派生 |
| I26 | 三个 UUID | `ledger_id` 用 uuidv5 |
| I27 | `registered_at` | `clock_timestamp()`，注明不可信 |

### §9 六项残留

| # | 项 | 状态 |
|---|---|---|
| 9-1 | 安装资产包 | **草案已产并隔离验证通过**，待签发 |
| 9-2 | profile 字面量 | 同 I23 |
| 9-3 | 四个标识字段生成规则 | 同 I25 / I26 |
| 9-4 | F 存储三项（路径根、UID/GID、权限位） | **`/var/lib/dayu/o20-original-f/v1`**（采既有架构规划 `plan-r2.md:7`，非推荐值）、属主为写入进程 UID、目录 `0700` / 发布文件 `0400` |
| 9-5 | `app.tenant_id` 注入 | 同 Q32 Q3 |
| 9-6 | 容器约束 | digest 钉死、独立数据卷、非 root |

**9-1、9-2 必须在部署前定**，其余可随部署一并确认。

---

## 第 4 层：签收（最后一步）

责任方已确定为 owner 本人兼任。**授权已给（含签发），但目前仍无一份签署纪录。**

- [ ] 1. 接受 P-REAL 规范 r2
- [ ] 2. 确认 I16–I27
- [ ] 3. 签发 P-REAL 安装资产包（含七份 SQL 的准确 SHA-256）
- [ ] 4. 接受 G1 定义 + 裁定 X1/X2/X3
- [ ] 5. 接受 G2 定义 + 裁定 Y1/Y2/Y3
- [ ] 6. 执行首次正式部署

> **第 6 项从"授权并执行"改为"执行"**：owner 已于 2026-11-24 授权部署。剩余的是动作，不是许可。
> 第 1–5 项仍是**内容裁定**，授权不等于内容已定。

三项应绑定同一份 G3 部署完成记录，并注明系兼任。

---

## 部署前必须定值（已按推荐确认）

**owner 于 2026-11-24 确认："按照你推荐的"。以下六项按推荐值定案。**

| # | 项 | **确定值** |
|---|---|---|
| 1 | I23 / §9-2 profile 字面量 | `DAYU_PRODUCTION_V1`；约束用**模式** `CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$')`，不用等值 |
| 2 | I16 租户模型 | **一库多 tenant**，应用 6 处 DDL 改动（见 `BUNDLE-r1.md` §3.2） |
| 3 | §9-4 F 存储 | 路径根 **`/var/lib/dayu/o20-original-f/v1`**（既有架构规划，非我的推荐值，见下注）；属主须为**实际写 F 的进程 UID**，目录 `0700`；**发布文件 `0400`**（临时文件写入时为 `0600`，发布前改写）；`nlink` 必须为 1 |
| 4 | §9-6 容器 | 镜像按 **digest** 钉死（`image@sha256:…`，不用 tag）；独立数据卷，与 F 存储分开挂载；进程**非 root** |
| 5 | §9-2 命名 | 同第 1 项 |
| 6 | 安装资产包签发 | 七份 SQL 的 SHA-256 见下表 |

### 七份资产的固定摘要

```
d2b194983b0c804179278297715b88842ab57642c4c0d108b1d1f539ab523c65  preal-o20-recovery-registration.sql
4072213e6ead5305b65ee7443e62553c044a1d4ade335aa2eb370673a062664a  preal-o20-recovery-event-evidence.sql
a8b0e43211aa1ed7966f3875271aba9889e6c227ecb30efcc3e3ed63e7f27c17  preal-o20-consumed-send-intent-binding.sql
e7db0a4109b9c0c4b8203690df8c086392aa621043978986b724ca0699579bfa  preal-o20-consume-locks.sql
efda27bb2298b0d91a0da444fba8e2a3641ff894497f1c44e4437857bb9e8719  preal-o20-consume-dispatch-codec.sql
42e895de8866c99f84666c699d0503c4ae39cd4edd607f248441cf3d50d34d5f  preal-o20-consume-send-authority.sql
01c5941651a34a0e7f805a5d3823c1b216d67a94282a4b599337a6bef3be5ed1  preal-o30-consumed-research-result.sql
```

与 `manifest.json` 逐项一致，与 `utils/install_shadow_o20_recovery_staging.py` 的 `_PREAL_PINS` 一致。

> **这三方一致只证明"字节未被改动"，不构成签发。**
> `manifest.json` 的 `status` 仍为 `DRAFT_NOT_ISSUED`，本清单第 4 层也没有任何签署纪录。
> 签发需要 owner 的显式签署动作与可追溯记录；摘要固定是签发的前提，不是签发本身。
>
> 核实更正（2026-11-24，Codex 复核 M9）：初版本节标题写"已签发"，与 manifest 和本清单自身冲突。

### 确认第 1 项的取舍（明确记录）

从等值约束改为模式约束，**改变了 B1 原合同的一个强制点**：

| | B1 | P-REAL |
|---|---|---|
| 约束 | `CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')` | `CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$')` |
| 效果 | 值必须逐字相等 | 值必须匹配模式 |
| 代价 | —— | "profile 到底等于什么"不再由 CHECK 强制，改由运行时读取 |

**收益：** 将来上 `DAYU_PRODUCTION_V2` 无需重建数据库。行仍然 append-only 不可改。
**owner 已知悉并采纳。**

### 首次正式登记的输入与读回

| 时点 | 需要留存的输入或证据 | 当前状态 |
|---|---|---|
| 启动专用影子库前 | 正式库名 `TARGET_DATABASE` 和所用 Docker 实例 | 已安装 `colima` 专用实例的 `dayu_preal_shadow`，见 [实际安装记录](FIRST-SHADOW-DEPLOYMENT-RECORD.md) |
| 首次写入账本前 | 固定安装 ID、业务签发的首个租户 UUID、固定账本 UUIDv5 命名空间 | 隔离已验证，正式值待登记 |
| 启动之后、安装之前 | 同一实例独立采集的系统标识、库 OID、库名和 PostgreSQL 版本 | 实际系统标识、库 OID 和版本已读回，见安装记录 |
| 账本提交之后 | 原账本 ID、登记时间，核对数据库锚点、恢复角色与 F 写入身份 | 同实例合成演练通过，随正式部署记录留存 |
| G1/G2/Q32 接线 | 两类签署用途、公钥的来源、批准的部署摘要、真实交付与历史原件 | 决策及原件待接入，Q32 SQL 为隔离已验候选 |
| G3 签收 | 同一启动周期的拓扑、恢复会话及原 F 观测，且登记锚点逐项一致 | 正式实例材料及责任方签署待补 |

离线包已从空目录解包，并在隔离实例实测了[部署执行单](DEPLOYMENT-RUNBOOK-r1.md)中的安装与登记命令。基础包 `preal-offline-ledger.tar.gz` 的 SHA-256 为 `0a04b9364f92454069e593ab9514d75386496d198cb94fe936dec39443e9ed25`。Q32 扩展候选 `preal-q32-extension.tar.gz` 的 SHA-256 为 `e2a8b10ebc5b4e621855367dd363e39e27d45eb481430bbcfd1f65b60fb9f935`。

### 其余项仍待裁定

第 0 层 B/C、第 1 层 Q32 Q1–Q5、第 2 层 G1/G2 细节（D/X/Y）仍待定。相关决策用于正式 G1/G2/Q32 接线及签收。基础设施安装依赖上表中对应时点的输入。

### 可以在部署后再定的（不阻塞）

| 项 | 为何可延后 |
|---|---|
| Q32 Q1–Q5 | Q32 是回执导入，部署后才接入 |
| G1 D1/D4/D6、X1/X3 | 定义 G1 交付合同，需先有实例 |
| G2 D1/D2/D3、Y1/Y2/Y3 | 同上 |
| X2 / Y3（强度上限接受） | 属签署要素，随 G1/G2 接受时一并确认 |

---

## 与门状态的关系

**全部勾选完毕，门也不会自动打开。**

- G1/G2/G3 关闭 = 签收 + 实现验证都完成
- S1 / S2 **仍然 BLOCKED**，`plan-r2.md:162` 依然有效
- 本清单只解决"谁在什么时候决定什么"，不解决"决定之后能不能跑通"

---

## 不在本清单内的两件事

| 事项 | 为何不在 |
|---|---|
| Git 对象恢复 | 需人工 sudo，与裁定无关。见 `HANDOFF-TO-CODEX.md` §5.3–5.4 |
| V2 三条不可构造断言 | 已在 `BUNDLE-r1.md` §6 记录，签发时知悉即可，无需裁定 |

---

## F5 阶段一后继资产（2026-11-25，追加记录）

本节不覆盖上文七资产前像；新增第八份后继资产并形成新的**待签发草案集合**。它删除 Q32 对 O20 绑定表的条件式反向授权，app 只可执行 `dayu_o20_api.read_consumed_send_intent_binding_v1`，绑定表 ACL 不放宽。

```text
26a1c18cfe595c4e8c5a9f473097f26f9cedcb7550b90211ca4622826b0c32c9  preal-o20-q32-binding-reader.sql
```

- [ ] owner 复核并签发 manifest 中八资产的有序摘要集合。
- [ ] owner 裁定 `dayu-cli init` 的 profile 配置名、P-REAL 目标身份来源，以及 B1 是否仅限测试 fixture。

未完成上述裁定前，不修改 `runner.py`，不新增 `o20_profile_schema.py`，本追加记录不构成签发。

## F4-a SQL 后继资产与 F5 reader UUID 对齐（2026-11-25，追加记录）

本节保留上文全部摘要前像，只记录本轮新增守卫与 reader 更新后的磁盘摘要；仍为**待签发九资产草案集合**，不是部署或验收证明。

| 资产 | 源 SQL SHA-256 | P-REAL 输出 SHA-256 |
|---|---|---|
| `staged-o20-q32-binding-reader.sql` → `preal-o20-q32-binding-reader.sql` | `e020a1f969277c88e3a6acd28f2e16fd396c9b0d7b3cf43bfc89efae68e57eb9` | `b94579a75f8847de5f57b358752af40799c8c2c7e404907626c579c235fe044b` |
| `staged-o20-host-projection-consume-guard.sql` → `preal-o20-host-projection-consume-guard.sql` | `8ffde2c4f85f670caf74579b40d6602441b616b375b42873e28953a4ed2c1717` | `06524ba5e635bab7ed297c13bab242828ea223580a4ed1a848c74578b7f59edc` |

reader 将会话租户转为 UUID 后比较，大写十六进制不再与同一租户误判不等；不同租户仍拒绝。守卫在原 consume 之后、O30 之前安装：投影经独立 relay 入口写入，逐项核对 12 个 Host 字段后才能进入原四写 core；core 改名后撤销全部非 owner EXECUTE。投影 RLS/FORCE RLS、ALWAYS 不可变触发器及 relay 只获入口 EXECUTE 的约束不放宽既有 ACL。

manifest 其余七个旧条目及 binding 摘要保持不变。九资产安装顺序见 `preal-install/manifest.json`；转换计数同时覆盖表 CHECK 与 relay 查询的 profile 模式转换，由独立 lint 从源文本重算。

- [ ] owner 复核并签发九资产有序摘要集合；旧集合的摘要前像不可覆盖。
- [ ] 独立复跑两 profile 的逐字段拒绝、ARC/invocation/event/binding 零变化、投影重放与 ACL，并保留 Q32/O20 两种安装顺序的 ACL 一致性验证。
- [ ] owner 裁定 relay 独立 DSN 与凭据归属；此前 F4-b 的 Host 捕获、Service 编排与正式接线仍 BLOCKED。

本轮只交付 F4-a SQL 半边与 F5 小修。合成投影测试不证明 native Host 来源，固定摘要不构成签发；`dayu-cli init` 的 profile 和部署身份裁定门不变。

## F4-a relay 已有 key 冲突分类修订（2026-11-25，追加记录）

本节只追加修订摘要，不覆盖前节 guard 版本或 reader 摘要。两 profile 的 relay 已改为对已有 key 先读再比较；单项 epoch、ordinal 或叶数据漂移按 `55000/O20_HOST_PROJECTION_CONFLICT` 拒绝，不再先进入 INSERT 的 CHECK 而误报 `23514`。缺 key 仍使用 INSERT ON CONFLICT 并读回比较，保留并发首写处理。

| 资产 | 源 SQL SHA-256 | P-REAL 输出 SHA-256 |
|---|---|---|
| `staged-o20-host-projection-consume-guard.sql` → `preal-o20-host-projection-consume-guard.sql` | `a559b808c3f1b4a1a42a5e59d52457a53dd28bc14089aca84d8034911c19814a` | `4c316eb055db27b510d49f3b5642dd61de29d38de1dafc799e0812baeeeb0204` |

源及输出正文均为 196 行（按 manifest 的 `split("\n")` 计数，含末尾空行），BUNDLE 展示源文件 195 行、九资产合计 1878 行。转换计数不变：profile CHECK 1、relay profile 查询 1、schema 18、relay 角色 6、recovery 角色 3；独立 lint 重新从磁盘源文件核对。manifest 其余八个条目及安装顺序不变，binding 摘要不动。

- [ ] owner 复核本次 guard 修订摘要及两 profile 冲突分类的独立验证；本记录仍不构成签发。

F4-b 未接线、relay 独立 DSN 归属及原有签发、正式验收裁定门保持不变。
