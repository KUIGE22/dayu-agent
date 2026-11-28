# G1 — 可信 relay 交付 F 及来源证据（合同草案 r1）

> **SUPERSEDED_BY：`g1-trusted-delivery-definition-r1.md`（2026-11-24）。**
> owner 已确认"原合格 Host/A2 会话"原件从未被生产过，本文件依赖的外部参照不存在。保留以留痕。

- 状态：`SUPERSEDED`
- 门定义：`plan-r2.md:25`
- owner：原 Host / A2 / relay owner
- 依据材料：`plan-r2.md:25`（门定义）、`:31–48`（类型候选）、`:58`（F 边界）、`:60–68`（IPC 帧）
- 本文件是合同草案。owner 接受并签署前，G1 保持 `BLOCKED`。

---

## 1. 门要什么

G1 要求一条链：**原合格 Host/A2 会话 → 可信 relay → 实际交付 F 与来源证据**，且这条链可被独立验证。

这句话里有三个词至今没有定义：

| 词 | 现状 | 影响 |
|---|---|---|
| **原合格**（qualified） | 无判据 | 无法区分"合法的 Host 会话"与"任意本地进程" |
| **可信 relay**（trusted） | 无认证方式 | relay 可能被冒充，或越权代读 |
| **来源证据**（provenance） | 有字段无生成规则 | `origin_sha256` 只能证字节一致，不能证出处 |

**G1 缺的不是字节格式，是信任根。**

---

## 2. 已经存在、不需要重做的部分

这一点必须先说清楚，因为它决定了 G1 的工作量：

| 已有 | 位置 | 状态 |
|---|---|---|
| IPC 帧格式 | `plan-r2.md:64` | 30B header（`DO20FIPC` + version 1 + kind + request_id + payload_len）已完整定义 |
| Parent wire | `plan-r2.md:66` | 固定 88B：tenant16 ‖ job16 ‖ invocation16 ‖ version u64be ‖ intent32 |
| PUT payload | `plan-r2.md:66` | parent88 ‖ f_len u32be ‖ F，1..271796 字节，帧上限 271888 |
| PUT 响应 | `plan-r2.md:68` | disposition u8 ‖ parent88 ‖ f_len4 ‖ F ‖ f_transport_sha32 ‖ origin_manifest_sha32，上限 271953B |
| LOAD payload | `plan-r2.md:66` | 仅 parent88 |
| LOAD 响应 | `plan-r2.md:68` | parent88 ‖ f_len4 ‖ F ‖ manifest_len4 ‖ manifest ‖ 两个 sha32，上限 337492B |
| 错误 kind | `plan-r2.md:64` | `0xFF`，request_id 必须逐字回传 |
| 类型候选 | `plan-r2.md:31–48` | `BusinessParentV1` / `PutCandidateRequestV1` / `OpaqueStoredCandidateV1` 等已列 |
| 组件实现 | `o20_f_ipc_codec.py` / `o20_f_record_store.py` | S0a/S0b 已实现并验证 |

所以 G1 的开放问题集中在三个地方：**谁有资格连、凭什么说这批字节是原 F、交付完成后能主张什么。**

---

## 3. 参与方与信任边界

`plan-r2.md:58` 已经给出骨架：relay 只 PUT，recovery 只 LOAD；allowlist 按 `(peer 实际 UID, action, parent 全五字段)` 精确匹配；拒绝必须发生在读文件之前，且不泄露他人槽是否存在。

需要补的是每个参与方的**身份来源**：

| 参与方 | 能做什么 | 身份从哪来（**待定**） | 不能做什么 |
|---|---|---|---|
| 原 Host/A2 会话 | 产生 F 与来源材料 | ? | 不能直接读写 F 存储 |
| relay | 执行 PUT | ? | 不能 LOAD、不能跨 tenant |
| recovery reader | 执行 LOAD | ? | 不能 PUT、不能跨 tenant |
| `dayu_platform_function_owner` | 拥有 SECURITY DEFINER 函数 | PostgreSQL 角色 OID | 不能登录 |
| Service callee 边界 | 决定是否接受 relay 的交付 | ? | 不能自证 |

---

## 4. 待 owner 决定的条目

### D1 — "原合格会话"的判据

必须回答：一个 Host/A2 会话在什么条件下算"合格"？

候选方向（互相排斥或可组合，需 owner 选）：

- [ ] 依据 OS 凭据：会话进程的实际 UID/GID + 可执行文件路径 + 启动时刻
- [ ] 依据安装期签发的 allowlist：`(UID, action, parent 五字段)` 三元组
- [ ] 依据握手材料：会话持有某个安装期分发的秘密（**与 `plan-r2.md:48` 的"不写 token/capability"存在张力，选此项需说明如何不违反**）
- [ ] 其他

同时必须定义：判据失效后如何撤销（见 D6）。

### D2 — relay 的身份认证

- [ ] `SO_PEERCRED`（`AF_UNIX` 同主机，内核提供 UID/GID/PID）
- [ ] 允许清单 + peer 凭据双检
- [ ] 其他

**必须说明：** UDP/TCP 无法提供 peer 凭据，若选网络通道则 D1 的判据需要另一套机制。`plan-r2.md:62` 已规定每连接一个 request/response、发送后 half-close、接收端必须见 EOF 才 dispatch。

### D3 — allowlist 的内容与签发

`plan-r2.md:58`：「allowlist 按 (peer 实际 UID, action, parent 全五字段) 精确匹配，来自管理员只读安装 profile，非请求字段」。

待定：

- 格式（文件？数据库表？两者？）
- 签发者（谁有权写）
- 刷新语义（进程启动时读一次 / 每次请求读）
- 存储位置与权限（谁能读，必须拒绝谁读）
- 拒绝时是否留痕

### D4 — F 的来源证明链

这是 G1 最实质的一项。当前 `origin_sha256` 只能证明"这批字节的摘要是什么"，不能证明"它是原 Host 从原业务产生的"。

必须定义：

1. 谁生成 origin 材料（原 Host？A2？relay？）
2. 材料内容（`OriginBundleCandidateV1` 的 manifest 与 items 各含什么，见 G2 草案 §4）
3. 谁对它签名或盖章
4. 验证方如何独立复核
5. 复核失败时的错误语义

**这一项与 G2 的 D1–D4 高度重叠。建议两份合同合并审阅，避免定义出两套互不兼容的 provenance。**

### D5 — "交付成功"的判据

`plan-r2.md:39` 已经区分了 `OpaqueStoredCandidateV1`（候选耐久）与 `OpaqueObservedCandidateV1`（只读观察）。G1 需要明确：**PUT 返回 `disposition = CREATED_CANDIDATE_DURABLE` 时，调用方究竟被允许主张什么？**

- [ ] 仅"字节已写入且读回一致"
- [ ] 加上"来源材料已验证"
- [ ] 其他

必须显式声明不能主张的东西（生产 F、历史完成、可派发对象）。

### D6 — 撤销与失效

- 会话凭据 / UID / allowlist 条目被撤销后，已写入的 F 如何处理
- relay 被判定失陷后的止损动作
- 是否需要在 F 记录里绑定签发时的 allowlist 版本

### D7 — 错误的对外语义

`plan-r2.md:64` 定义了 `0xFF`，但错误**内容**未定义。需要一份封闭枚举，且必须满足 `plan-r2.md:58` 的"不泄露他人槽存在性"：

- 越权与不存在必须返回同一错误
- 不得回传被拒绝对象的 ID、路径或摘要

### D8 — 审计留痕

每次 PUT/LOAD 留下什么、存在哪里、谁能读、保留多久。

---

## 5. 可验收断言（草案）

owner 接受条目后，这些变成可测的：

| # | 断言 |
|---|---|
| P1 | 帧头恰好 30B，magic 为 ASCII `DO20FIPC`，version = 1 |
| P2 | Parent wire 恰好 88B，version 为 u64be 且 ≤ signed i64 max |
| P3 | PUT payload 长度精确等于 `92 + f_len`，`f_len ∈ 1..271796` |
| P4 | 发送后 half-close，接收端见 EOF 才 dispatch，额外尾字节被拒 |
| P5 | 响应 `request_id` 与请求逐字相同；ID 不作幂等键、不作认证 |
| P6 | 未通过 D1/D2 判据的 peer，在读任何文件之前被拒 |
| P7 | 越权与不存在的拒绝响应不可区分 |
| P8 | 每个请求使用独立的 B1 snapshot（`plan-r2.md:56`），`session_user = o20_job_recovery`、`current_user = dayu_platform_function_owner`、`role = none` |
| P9 | `f_transport_sha256` 只核字节，不充当认证；两者不得混用 |
| P10 | `historical_completion` 恒为 `UNKNOWN`，不因 frame 完整或 hash 一致而升级 |
| P11 | LOAD 响应不超过 337492B；manifest 不超过 65536B |
| P12 | 失败不产生随机/伪造 request_id |

---

## 6. 与其他门的依赖

| 门 | 关系 |
|---|---|
| G2 | D4 与 G2 的 manifest 格式必须一致，否则 origin 无法离线复核 |
| G3 | P8 依赖 P-REAL-core 的角色与版本（D1 已定为 16.14） |
| S1 | S1 在 G1/G2 关闭前 `BLOCKED`（`plan-r2.md:151`） |

**注意方向：** G1 不依赖 G3 的部署完成，但 P8 的验收需要至少一个满足 P-REAL-core 的实例。所以实际顺序是：G1 合同接受 → G3/core 部署 → G1 验收。

---

## 7. 本文件不做的事

- 不定义字节格式（已有，见 §2）
- 不构造 stub / 回调 / qualified 类来填空（`plan-r2.md:25`）
- 不实现任何代码
- 不代替 owner 判定 D1–D8
