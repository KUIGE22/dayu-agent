# G2 — 历史 origin / 祖先 closure 的离线可复核导出（合同草案 r1）

> **SUPERSEDED_BY：`g2-history-closure-definition-r1.md`（2026-11-24）。**
> owner 已确认"原已核历史 owner"及其封存原件从未存在，本文件的核心背书机制无签发主体。保留以留痕；其 §5 的三条张力在新文件中已逐条处置。

- 状态：`SUPERSEDED`
- 门定义：`plan-r2.md:25`
- owner：原 Host 历史 / 部署 origin owner
- 依据材料：`plan-r2.md:25`（门定义）、`:35–46`（类型候选与函数）、`:56`（B1 snapshot 作用域）、`:64–68`（LOAD 帧）
- 本文件是合同草案。owner 接受并签署前，G2 保持 `BLOCKED`。

---

## 1. 门要什么

G2 要求：**原已核历史 owner 能导出一份完整的 origin / 祖先 closure，且该导出可在离线环境独立复核。**

拆成三个必须同时成立的条件：

| 条件 | 现状 |
|---|---|
| **完整**（closure 无缺项） | 无定义：什么算祖先、闭包边界在哪 |
| **可离线复核** | 有 `OriginBundleCandidateV1` 类型，但 manifest 是裸 `bytes`，没有格式规范 |
| **原已核**（由原 owner 背书） | 无背书机制：任何人生成一批字节都能填进去 |

**G2 缺的不是传输通道，是 manifest 的语义。**

---

## 2. 已经存在、不需要重做的部分

| 已有 | 位置 | 状态 |
|---|---|---|
| LOAD 请求 | `plan-r2.md:66` | payload 仅 parent88，无 retained/proof/hash/path/origin selector 字段 |
| LOAD 响应 | `plan-r2.md:68` | parent88 ‖ f_len4 ‖ F ‖ manifest_len4 ‖ manifest ‖ f_transport_sha32 ‖ origin_manifest_sha32，上限 337492B |
| manifest 上限 | `plan-r2.md:68` | 65536B |
| origin 类型 | `plan-r2.md:36–37` | `OriginItemBytesV1 {role, index, raw}` / `OriginBundleCandidateV1 {manifest_bytes, items}` |
| 只读性 | `plan-r2.md:56` | 每次 LOAD 使用独立 B1 snapshot，`read_only = on`、`repeatable read` |
| 完成状态 | `plan-r2.md:52` | `historical_completion` **恒 `UNKNOWN`** |
| 候选函数 | `plan-r2.md:46` | `_service_load_history_v1` 标注"仅 G1/G2/G3 关闭后才可实现/开放" |

**`historical_completion` 恒 `UNKNOWN` 这一条是 G2 的核心张力所在，见 §5。**

---

## 3. 参与方与信任边界

| 参与方 | 能做什么 | 不能做什么 |
|---|---|---|
| 原已核历史 owner | 导出 closure | 不能声称导出即等于完整 |
| 离线复核者 | 独立验证 manifest 与 items | 不能访问原环境 |
| recovery reader（`o20_job_recovery`） | 执行 LOAD | 不能 PUT，不能跨 tenant |
| relay（`o20_host_relay`） | 执行 PUT | 不能 LOAD |
| `dayu_platform_function_owner` | 拥有 SECURITY DEFINER 函数 | 不能登录 |

**离线复核者在定义上是不可信的第三方。** 合同必须假设它没有原环境访问权、没有原 owner 的私钥、也不知道 manifest 之外的任何上下文。这是 G2 与 G1 最大的区别：G1 的验证方在信任边界内，G2 的验证方在边界外。

---

## 4. 待 owner 决定的条目

### D1 — manifest 的字节格式（最关键）

`plan-r2.md:36` 只写了 `manifest_bytes: bytes`，没有规范。必须定义：

- 编码（建议：UTF-8 canonical JSON，或确定性二进制 TLV；**必须禁止键序不定、浮点数、依赖 locale 的序列化**）
- 必填字段集
- 版本字段与向前兼容策略
- 摘要计算范围（`origin_manifest_sha32` 覆盖哪些字节、是否含自身）
- 长度上限如何执行（65536B 是硬上限还是建议值）

没有这一条，`origin_manifest_sha32` 只是一个数字，任何东西都能声称自己是 manifest。

### D2 — closure 的定义

必须回答：

1. **"祖先"指什么？** 业务 parent 链？文件版本链？投递链？三者都算？
2. **闭包的终止条件**（root 在哪、root 如何被证明是 root）
3. **缺项如何表示**：是拒绝导出，还是导出时标注 `MISSING`？若允许缺项，"完整"一词如何还成立
4. **DAG 还是线性链**（若存在合并祖先，`index` 单值字段不够用）

### D3 — role 枚举的闭集

`OriginItemBytesV1.role` 目前是"closed enum"但没有列出取值。

必须给出完整取值表，并说明：

- 每个 role 的语义
- 每个 role 是否必现（至少一条 / 至多一条 / 任意条）
- 未知 role 的处理（拒绝 vs 忽略）——**建议拒绝**，忽略会让"完整"退化

### D4 — "原已核"的背书机制

这是 G2 的门字（gate word）。必须定义：

- 谁签（原 owner 的什么身份）
- 签什么（manifest 摘要？整个 bundle？）
- 用什么材料签（密钥？安装期记录？DB 内不可变行？）
- 离线复核者如何在没有原环境的情况下验证签名
- 签名失效（密钥轮换、owner 离职）时已导出 closure 的效力

**若无法给出机制，G2 应明确记为 `UNDEFINED` 而非勉强接受一个自证的方案。**

### D5 — `historical_completion` 的语义

`plan-r2.md:52` 已规定恒为 `UNKNOWN`。G2 必须回答：

- 什么条件下允许它**不再是** `UNKNOWN`（若永不改变，则明说"永不变"，并把"完整"的定义与它解耦）
- 若永远 `UNKNOWN`，那么"完整 closure"的主张由谁、凭什么叫得出

这与 D4 直接耦合。一个诚实的组合是：`historical_completion` 永为 `UNKNOWN`，完整性由 D4 的背书 + D2 的 DAG 遍历证明承担。这个组合需要 owner 明确采纳或否决。

### D6 — 导出的一次性与可重复性

- 同一 parent 多次 LOAD 是否必须返回逐字节相同的 manifest（**建议必须**，否则离线复核无意义）
- 若底层历史发生追加，已导出 closure 是否失效
- 是否需要在 manifest 中锁定导出时刻

### D7 — 大小与分片

`337492B` 的响应上限是硬约束。closure 超出时的处理：

- 拒绝（**建议**：宁可 `BLOCKED` 也不分片，分片会让"完整"变成需要额外契约的概念）
- 分片（若选此项，需额外定义分片标识、顺序、完整性证明）

### D8 — 错误的对外语义

与 G1 的 D7 同理：越权与不存在不可区分，错误不得回传被拒绝对象的 ID / 路径 / 摘要。

---

## 5. 核心张力（必须在合同中显式处理）

这一节不列选项，只陈述事实，供 owner 在签字前考虑：

1. **"完整"与 `historical_completion = UNKNOWN` 互斥**，除非完整性有独立证明路径。若 G2 接受一个恒 `UNKNOWN` 的完成状态，同时声称"完整 closure 已导出"，这两句话在逻辑上不能同时成立。
2. **离线复核者无法区分"真的没有更多祖先"与"导出方少给了"**。前者是完整，后者是缺失，两者在只看到导出物的前提下不可区分。唯一的出路是 D4 的背书：由原 owner 为"这就是全部"作证。这也意味着 **G2 的强度上限等于 D4 的强度**。
3. **manifest 格式若由实施者定义，G2 无法关闭**。`plan-r2.md:25` 明确禁止实施者用 stub / qualified 类填空。

---

## 6. 可验收断言（草案）

| # | 断言 |
|---|---|
| P1 | LOAD 请求 payload 恰好 88B，无额外 selector 字段 |
| P2 | LOAD 响应不超过 337492B，manifest 不超过 65536B |
| P3 | `manifest_len4` 与实际 manifest 字节数一致，无填充 |
| P4 | 同一 parent 重复 LOAD 返回逐字节相同的 manifest 与 items |
| P5 | `origin_manifest_sha32` 按 D1 定义的范围计算，且可被独立重算 |
| P6 | `f_transport_sha32` 与 `origin_manifest_sha32` 分别校验，互不替代 |
| P7 | 未知 role 被拒绝，不被静默忽略 |
| P8 | 每次 LOAD 使用独立 `repeatable read` + `read_only = on` snapshot |
| P9 | 越权与不存在返回同一错误，且不含对象标识 |
| P10 | `historical_completion` 的输出值与 D5 的裁定一致（当前为恒 `UNKNOWN`） |
| P11 | 导出结果在无原环境的机器上可完整重算全部摘要 |

---

## 7. 与其他门的依赖

| 门 | 关系 |
|---|---|
| G1 | D1 的 manifest 格式必须与 G1 的 D4（来源证明链）一致，否则同一批 F 会有两套 provenance |
| G3 | P8 依赖 P-REAL-core 的角色与版本 |
| S2 | S2 需要 `_service_load_history_v1` 开放，而该函数标注"仅 G1/G2/G3 关闭后"（`plan-r2.md:46`） |

---

## 8. 本文件不做的事

- 不定义 manifest 格式（D1 属 owner）
- 不定义 closure 边界（D2 属 owner）
- 不提供签名/背书方案的实现
- 不构造 stub / 回调 / qualified 类填空
- 不修改任何受保护文件
