# 两个 worktree 的合并记录（2026-11-24）

本目录曾由两个会话并行维护，2026-11-24 完成合并。此文件记录合并了什么、为什么这样合并、以及仍未解决的分歧。

---

## 1. 合并前状态

| | `O16-O20-Canonical-F-Decoder-worktree-20261123` | `O20-PREAL-PortableDelivery-worktree-20261124`（Codex） |
|---|---|---|
| G1/G2 框架 | 已重划为"首次定义" | **未更新**，仍按"向责任方索取原件" |
| Q32 | 契约 r2（五问分析，无实现） | **签署交付候选 + 两份受限 SQL** |
| G2 背书 | 指出原"历史 owner"不存在 | **给出签名截点方案** |
| P-REAL 资产 | 生成 + lint | 修复 `::regclass` → `to_regclass` |
| 采集工具 | 无 | **F1–F10 采集入口全套** |
| README 门状态 | 已更新（三门 RESCOPED） | 停在 11-23 |

**两条路线看似互斥，实际互补：**

- 律 1 承认"原件从未存在"，改为定义合同
- 律 2 构造签署机制，使原件**可以被生产出来**

合并后的关系是：**Codex 的签署机制是重划后合同的具体实现**。

| 合同条款 | 对应实现 |
|---|---|
| Q32 r2 的 Q2（F 来源绑定） | `DAYU_O20_Q32_DELIVERY_V1` 独立接收方签署 |
| G2 的 D4（背书机制） | `DAYU_O20_G2_HISTORY_CUTOFF_V1` 保全方截点签署 |
| Q32 r2 的 Q1（owner 身份） | 签发登录与执行登录分离 |
| Q32 r2 的 Q4（授权时机） | 专用禁止登录角色，事务内授予并撤销 21 列插入权 |
| Q32 r2 的 Q5（谁提交） | `O20Q32ExecutionService.execute` 独立提交 |
| P-REAL §6 的采集步骤 | `utils.observe_preal_*` 与 `prepare_preal_evidence_bundle` |

---

## 2. 合并动作

### 2.1 从 Codex 侧取回

| 文件 | 行数 | 说明 |
|---|---|---|
| `q32-signed-delivery-candidate.md` | 33 | Q32 签署正文与核验顺序 |
| `q32-source-lock-candidate.sql` | 138 | 受限来源入口 |
| `q32-restricted-write-candidate.sql` | 241 | 受限写入 |
| `g2-signed-history-candidate.md` | 16 | G2 截点签署 |
| `preal-definition-r2.md` | 312 | Codex 版新增 §6 采集工具说明 |
| `preal-install/preal-o20-recovery-registration.sql` | — | `to_regclass` 修复 |
| `preal-install/manifest.json`、`preal_lint.py` | — | 随 SQL 修复同步更新 |

### 2.2 同步到 Codex 侧

- `g1-g2-contract-drafts-20261123/` 全部 7 个文件（含两份重划定义）
- `README.md`（门状态更新 + 新增四文件登记）
- `preal-install/BUNDLE-r1.md`（合并版，含 Codex 的 §3.5 与我的 V2 不可构造说明）

### 2.3 合并后的校验

```
preal_lint.py: 已校验文件数 7，全部通过
```

---

## 3. 仍未解决的分歧

### 3.1 门状态的定义

合并后 README 采用重划版：G1/G2 为 `RESCOPED`。

**但 Codex 的 `source-acceptance-evidence.md` 原文表述（"向责任方索取原件"）已被合入重划版**，所以这个分歧在文件层面已消除。真正需要 owner 确认的是：**是否接受重划本身**（见 `DECISION-CHECKLIST.md` 第 0 层 B、C 项）。

### 3.2 Codex 会话中的「我授权」——owner 已澄清

`q32-signed-delivery-candidate.md` 开头记录：

> 2026-11-24 收到 owner 在本会话回复「我授权」。

**owner 于 2026-11-24 澄清：该授权包含部署与签发。**

据此更新：

| 项 | 变化 |
|---|---|
| 首次正式部署 | 从"待授权"→ **已授权** |
| P-REAL 资产签发 | 从"待授权"→ **已授权** |
| 条款内容裁定 | **未变，仍待逐项定值** |

**这次澄清打开的是"可以做"，不是"已经做完"。** 部署动作已获许可，但部署所需的六项输入（I23 profile 字面量、I16 租户模型、§9-4 F 存储、§9-6 容器、§9-2 命名、资产包摘要签发）仍无取值，见 `DECISION-CHECKLIST.md`「部署前必须定值」。

本文件仍不把任何授权记为门签收。授权与签收是两件事：前者是许可，后者是对内容负责。

在澄清之前，`DECISION-CHECKLIST.md` 的所有勾选项一律保持未勾选。

### 3.3 observed.json 的 pending 字段

`shadow-delivery-portable-r2/observed.json` 的 `pending` 写着：

```json
["independent original G1/G2 deliverables", "first approved shadow deployment and G3 signature"]
```

第一项按重划已失效。该文件是运行记录，**未修改**；另见同目录 `STATUS-NOTE.md`。

---

## 4. 本记录不做的事

- 不判断哪条路线正确——两条都需要 owner 裁决
- 不把 Codex 的候选实现记为已接受
- 不把任何授权记为签收
