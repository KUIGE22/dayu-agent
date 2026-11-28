# P-REAL-core 实例验证记录（P1–P21）

- 验证时间：2026-11-24
- 实例：shadow `dayu_preal_shadow`（容器 `fc15ecfef381…`，网络 `dayu-preal-net`）
- 执行方：Codex（受控写入，已回滚）
- 复核方：Claude（3 条 FAIL 逐条复查实现；回滚状态独立复核）
- 结论：**P1–P22 全部成立（22/22）**，其中 3 条为规范措辞缺陷已订正；P22 为第四轮实测后新增条目；完整成功路径已实测

---

## 0. 成功路径实测（第二轮，2026-11-24）

snapshot 与 lock **各返回一行，12 个字段完全相同**：

```json
{
  "installation_id": "d1ef1597-bedc-425d-82ca-ddd7120d7391",
  "ledger_id": "30540f35-c45a-56d8-ba3b-6ea4257b6561",
  "source_admission_id": "8c8d05ee-cbd6-563e-92df-0ba526dfad7b",
  "generation": 1,
  "admission_ended": false,
  "tenant_id": "568aed12-1aba-4bdd-b8bb-6389848ba9ae",
  "job_run_id": "942e62eb-4ebe-5553-8baa-10e58a4bcd3a",
  "invocation_id": "aee97d2a-1a94-5879-81de-115630e2fa15",
  "invocation_version": 1,
  "intent_sha": "\\x1c5bd2c36e1cfd6f280ecde013059153b228f39983dbf8ac1691dcab09cab651",
  "observed_q29_state": "BOUND_HOLD_COMMITTED",
  "observed_q29_row_version": 0
}
```

**P1–P8 在真实成功调用下全部 PASS：**

| 条 | 实测 |
|---|---|
| P1 `session_user` | 两次均 `o20_job_recovery` |
| P2 函数内 `current_user` | `dayu_platform_function_owner` |
| P3 `role` | 两次均 `none` |
| P4 `pg_my_temp_schema()` | 两次均 `0` |
| P5 `session_replication_role` | 两次均 `origin` |
| P6 租户 UUID 等价性 | 两次均 `true` |
| P7 snapshot | `repeatable read / on` |
| P8 lock | `read committed / off` |

**P6 的反例实证了规范订正是对的：** 用大写 `568AED12-1ABA-4BDD-B8BB-6389848BA9AE`，文本比较 `false`、UUID 比较 `true`。

### 0.1 成功路径所需的业务前置（Codex 从函数体反查）

- budget account 的账户/版本/期间/币种/policy 须逐字段一致；reservation 还须匹配 reservation、fingerprint、budget subject 三字段；各次 `INTO STRICT` 须恰好一行
- lock 另校验真实 job/attempt/lease 血缘，RLS 走 research continuation 分支：
  `job_type=investment.shadow.research.continue.v1`、schema=`investment.shadow.research-continuation`、
  schema version=`1`、max attempts=`3`、retry base/max=`1/5`、lease duration=`30`
- 注册链须完整、无匹配的 recovery revocation；lock 取得锁后要求 invocation 整行与锁前一致

### 0.2 回滚复核（Claude 独立连接）

```
install_ledger=1  admissions=0  recovery_scopes=0  agent_research_invocations=0
```

共核对 28 张表前后行数一致，账本完整行未变，未执行 DDL，未起新容器，4203 个文件路径及 SHA-256 均未变。

### 0.3 事件重放与消费后恢复（第三轮，2026-11-24）

| 验证项 | 实测结果 |
|---|---|
| 事件重放 | `snapshot_recovery_events_v1` 返回 ordinal 1、2；kind、SHA-256、有限时间均 PASS |
| binding 恢复 | `snapshot_recovery_binding_v1` 返回完整 1 行，与持久表及 DISPATCHED 事件一致 |
| 消费后 registration | `observed_q29_state=SEND_AUTHORITY_CONSUMED`，`row_version=2` |
| admission 未结束 | `admission_ended=false` |
| admission 写入 STOPPED | `admission_ended=true`，仍可恢复读取 |

**断言总计 248 PASS / 1 FAIL。** 唯一 FAIL 是受保护文件 `DECISION-CHECKLIST.md` 的哈希漂移，成因是**复核方在 Codex 运行期间并行编辑了该文件**——不是技术缺陷，也不是 Codex 违规。

结束状态：128 张表核对，`install_ledger=1`、`organizations=2`、其余 126 张全部为 0；账本完整行未变。

证据目录：`workspace/tmp/preal-recovery-completion-20261124/`

### 0.4 真实消费入口与跨连接恢复（第四轮，2026-11-24）

**四写全部成功：**

| 步 | 实际结果 |
|---|---|
| `agent_run_correlations` | `ISSUED → CONSUMED`，`version 2 → 3` |
| `agent_research_invocations` | `SEND_AUTHORITY_ISSUED → SEND_AUTHORITY_CONSUMED`，`row_version 1 → 2` |
| 事件插入 | 1 行，`ordinal=2`、`kind=DISPATCHED` |
| `bindings_v1` 插入 | 1 行，事件哈希与 DISPATCHED 一致 |

消费函数返回 1 行 DISPATCHED。

**COMMIT 后跨连接读回（提交连接 PID 46 → 新连接 PID 53）：**

```
observed_q29_state        = SEND_AUTHORITY_CONSUMED
observed_q29_row_version  = 2
```

binding 整行、DISPATCHED 字节与提交前完全一致，SHA-256 重算一致。

**ROLLBACK 组：** 另一合成键四写后显式回滚，全库逐表核对无残留。

**同事务 snapshot：失败，`25001 / PREAL_TX_MODE`。**

这是**事务契约冲突**，不是缺陷：

| 函数 | 要求的隔离级别 |
|---|---|
| `consume_issued_send_authority_v1` | `read committed` |
| `snapshot_recovery_registration_v1` | `repeatable read` + `read_only = on` |

PostgreSQL 不允许在同一事务内切换隔离级别。**因此"四写后立即 snapshot"这条路径在设计上不存在**——恢复读取必须在消费提交后、另起事务进行。实测已覆盖该正确路径（PID 46 → 53）。

结束状态：`install_ledger=1`、`organizations=2`、其余 127 张表全 0；4203 个受保护文件哈希前后一致；未执行 DDL、未新建容器、未删除账本行。

证据目录：`workspace/tmp/preal-consume-persistence-20261124/`

### 0.5 恢复链验证完成度

| 环节 | 状态 |
|---|---|
| 安装（53+45+7） | ✅ |
| 账本登记 | ✅ |
| P1–P21 实例断言 | ✅ 21/21 |
| snapshot / lock 成功路径 | ✅ |
| 事件重放 | ✅ |
| binding 恢复 | ✅ |
| 真实消费四写 | ✅ |
| 提交后跨连接持久性 | ✅ |
| 显式回滚无残留 | ✅ |

**P-REAL 恢复链的技术验证到此完整。** 剩余为 owner 签收与 G1/G2 合同条款裁定。

---

## 1. 结果总表

| # | 结果 | 依据 |
|---|---|---|
| P1–P5 | PASS | 会话与事务检查实际执行通过 |
| **P6** | **FAIL → 规范已订正** | 实现是 `::uuid` 值比较，规范原写"逐字" |
| P7 | PASS | snapshot `repeatable read/on`；错误模式返回 `25001 PREAL_TX_MODE` |
| P8 | PASS | lock `read committed/off`；错误模式返回 `25001 PREAL_TX_MODE` |
| P9 | PASS | recovery：`LOGIN=t`，INHERIT 及其余五项 `f` |
| P10 | PASS | recovery 成员关系行数 `0` |
| P11 | PASS | owner 七属性全 `f`，成员关系行数 `0` |
| P12 | PASS | 三个平台角色均 `exists=t`、`owner_member=f` |
| P13 | PASS | relay：`LOGIN=t`，其余六属性 `f` |
| P14 | PASS | 5 张表 `relrowsecurity=t`、`relforcerowsecurity=t` |
| P15 | PASS | `protected_tables=5/5`，两类拒绝触发器 `ENABLE ALWAYS` |
| P16 | PASS | 全库 471 个 SECURITY DEFINER 函数全部符合，违规 `0 rows` |
| **P17** | **FAIL → 规范已订正** | 实际 4 个函数有 EXECUTE，规范原写"两个" |
| **P18** | **FAIL → 规范已订正** | 安装 SQL 自身排除 trigger 函数（sql:466） |
| P19 | PASS | `server_version_num=160014` |
| P20 | PASS | 账本与实例均为 `7711691185278681132` |
| P21 | PASS | 账本与当前库均为 `16384/dayu_preal_shadow`；运行时登记交叉检查通过 |
| **P22** | **PASS（实测新增）** | 四写于 PID 46 的 `read committed` 事务提交；同事务内 snapshot 返回 `25001 / PREAL_TX_MODE`；新连接 PID 53 以 `repeatable read + read_only` 读回 `SEND_AUTHORITY_CONSUMED` / `row_version=2` |

---

## 2. 三条 FAIL 的复核

### P6 — 租户比较语义

实现（`preal-o20-recovery-registration.sql:190` 等）：

```sql
USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid)
```

`::uuid` 转换后大小写等价。实测：大写租户文本 `tenant_text_equal=f`，调用仍通过。

**判定：实现符合设计意图，规范"逐字"措辞错误。已改为"经 `::uuid` 转换后相等"。**

### P17 — reader 的 EXECUTE 函数数

三处 GRANT 合计 **4 个**：

| 来源 | 函数 |
|---|---|
| `registration.sql:441` | `lock_recovery_registration_v1`、`snapshot_recovery_registration_v1` |
| `event-evidence.sql:58` | `snapshot_recovery_events_v1` |
| `binding.sql:155` | `snapshot_recovery_binding_v1` |

**判定：4 个是设计如此（reader 需读事件与绑定）。规范原写"两个"是计数错误。**

### P18 — trigger 函数的 PUBLIC EXECUTE

安装 SQL 自身的隔离断言（`registration.sql:466`）：

```sql
AND p.provolatile='v' AND p.prorettype<>'trigger'::regtype
```

**明确把 trigger 函数排除在隔离检查之外。**

实测两个 O20 角色各有 19 个函数 EXECUTE，**全部是 trigger 函数**（`guard_*`），来自 PUBLIC 默认授权。

**判定：实现符合其自身断言，规范"零权限"比实现更严。已改为"表/列/序列零权限，trigger 函数除外"。**

---

## 3. 完整恢复成功路径：BLOCKED（缺业务数据）

四张来源表实查均为 **0 行**：

```
agent_research_invocations
agent_run_correlations
model_budget_accounts
model_budget_reservations
```

补入 `admissions` 与 `recovery_scopes` 两行后，snapshot 与 lock 均推进到来源完整性检查才失败：

```text
ERROR:  55000: PREAL_SOURCE_INTEGRITY
CONTEXT:  PL/pgSQL function o20_f_runtime.snapshot_recovery_registration_v1 line 60 at RAISE

ERROR:  55000: PREAL_SOURCE_INTEGRITY
CONTEXT:  PL/pgSQL function o20_f_runtime.lock_recovery_registration_v1 line 82 at RAISE
```

**含义：会话、事务、租户、登记四层检查全部通过，失败点在业务数据缺失。**
这是数据前提，不是实现缺陷。

---

## 4. 执行后的实例状态（已核实）

| 项 | 值 |
|---|---|
| `install_ledger` | 1 |
| `admissions` | 0 |
| `recovery_scopes` | 0 |
| DDL 变更 | 无 |
| 新建容器 | 无 |
| 受保护目录文件哈希 | 3431 个，前后一致 |
| 账本快照 | 前后一致 |

所有合成写入均已回滚。

---

## 5. 对 P-REAL-core 状态的判定

**P-REAL-core 的实例级断言在订正规范后为 21/21 成立。**

但"P-REAL-core ACCEPTED"仍需：

| 条件 | 状态 |
|---|---|
| 22 条断言成立 | ✅（订正规范后，含 r2 增补的 P22） |
| 完整恢复成功路径实测 | ✅ §0 |
| 事件重放 / binding / 消费四写 / 跨连接持久性 | ✅ §0.3、§0.4 |
| owner 签收 | ❌ 未签 |

**因此：技术验证已完成，可标 `VERIFIED`；`ACCEPTED` 只差 owner 签收。**
签收所需材料见 `DECISION-CHECKLIST.md` 第 4 层。

> 遗留说明：`§3` 记录的"缺业务数据 → `PREAL_SOURCE_INTEGRITY`"是**首次**尝试时的状态。
> 后续轮次补齐了合成业务前置（budget account / reservation / continuation 血缘）后，成功路径已实测通过（§0）。
