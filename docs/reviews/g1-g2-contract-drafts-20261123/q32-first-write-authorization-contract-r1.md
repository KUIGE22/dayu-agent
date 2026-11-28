# Q32 — 首次写入授权入口契约（r1）

> **SUPERSEDED_BY：`q32-first-write-authorization-contract-r2.md`（2026-11-24）。**
> r1 误把 O20 四写函数 `consume_issued_send_authority_v1` 当作 Q32 入口。Q32 实际是
> provider 生命周期回执导入（`_provider_lifecycle_receipts.py:398/:425`，21 列）。
> 本文件的多条结论因此无效，保留仅为留痕，**不得作为依据**。

- 状态：`SUPERSEDED`
- 对应材料：`source-acceptance-evidence.md` §1 第四项
- 依据实现：`staged-o20-consume-send-authority.sql`（212 行，全文已读）、`staged-o20-consumed-send-intent-binding.sql`（151 行，全文已读）
- 性质：本文件定义"受限写入者如何取得已认证的 F、授权租户和原调用锁"。**不含任何 SQL 改动。**

---

## 1. 为什么这一项与前三项不同

G1/G2/G3 缺的是**外部签发的证据**，重划后变为**待接受的合同**。

Q32 缺的是一段**接线设计**。它不依赖任何外部当事人，纯粹是"谁能调用什么、凭什么"的问题。

但它有一个硬约束：`plan-r2.md` 要求**复用原写入器**，不得新造。所以本契约只能描述"如何接到原写入器上"，不能重新设计它。

---

## 2. 原写入器的实际形状

`consume_issued_send_authority_v1(p_job, p_attempt, p_fence, p_token_sha256, p_binding, p_max_event_bytes)`

### 2.1 一个决定性的结构事实

```
LANGUAGE plpgsql VOLATILE SECURITY INVOKER PARALLEL UNSAFE   -- sql:8
...
IF current_user <> 'dayu_platform_function_owner' THEN       -- sql:29
    RAISE EXCEPTION ... 'O20_CONSUMPTION_OWNER_REQUIRED'
```

**同时满足这两条，只有一种可能：**

- 它是 `SECURITY INVOKER`，所以函数体内的权限检查用的是**调用者的**身份
- 但它又要求 `current_user` 必须是 `dayu_platform_function_owner`
- 而该角色是 `NOLOGIN` 且 `pg_auth_members` 零成员（sql:18–20）

**推论：任何独立 LOGIN 角色都不能直接调用它。** 必须经由一个由 `dayu_platform_function_owner` 拥有的 `SECURITY DEFINER` 包装函数进入——包装函数内部 `current_user` 才等于 owner。

### 2.1.1 核实结果（2026-11-24）

已实测核对，推论成立，且情况比原推断更明确：

| 检查 | 结果 |
|---|---|
| 生产 SQL 中是否存在调用该函数的包装 | **不存在**。`grep` 全仓，调用方只有集成测试与安装器校验 |
| `staged-o20-consume-*.sql` 中是否有 `SECURITY DEFINER` | **没有**。四个消费相关文件全部是 `SECURITY INVOKER` |
| 测试如何满足 `current_user` 约束 | `SET LOCAL ROLE dayu_platform_function_owner`（`test_b0_staged_o20_b1_recovery_registration.py:1525,1639,1776,1864`） |

**关键：测试用 `SET LOCAL ROLE` 成功，是因为它持有 bootstrap 超级用户连接。** 超级用户可以 `SET ROLE` 到任意角色，不受 `pg_auth_members` 限制。

而 `dayu_platform_function_owner` 是 NOLOGIN 且零成员关系（sql:18–20）。**普通 LOGIN 角色在正式环境下无法重复这个动作。**

因此：**Q32 的进入机制在正式环境中尚不存在，必须新建一个 `SECURITY DEFINER` 包装函数。** 这是 Q32 接线契约的核心交付物，也是本文件最重要的一条结论。

### 2.2 四次写入

| # | 操作 | 表 | 触及列 |
|---|---|---|---|
| 1 | UPDATE | `agent_run_correlations` | `send_authority_state`, `version`, `updated_at` |
| 2 | UPDATE | `agent_research_invocations` | `state`, `row_version` |
| 3 | INSERT | `agent_research_invocation_events` | 9 列（`tenant_id`, `invocation_id`, `invocation_version`, `intent_sha256`, `event_ordinal`, `event_kind`, `event_bytes`, `event_sha256`, `occurred_at`） |
| 4 | INSERT | `staged_o20_consumed_send_intent_bindings_v1` | 20 列（该表全部列） |

每次写入后都有 `IS DISTINCT FROM` 回读校验（sql:159, :179, :195），不一致即 `O20_CONSUMPTION_WRITEBACK_MISMATCH`。

### 2.3 写入前的前置校验

函数在写之前已经验证（sql:46–136）：

- `(p_attempt, p_fence, p_token_sha256)` 必须等于原调用的 attempt/fence/token
- `arc.state = 'reserved'` 且 authority slot active
- job `leased`、未取消、attempt 序号匹配、lease 未释放
- 预算账户 `ACTIVE`、reservation `HOLD_COMMITTED`、effect_ordinal=0
- 事件序 0 的 `BOUND` 事件存在且摘要自洽
- 不存在 ordinal 1（即"已签发未消费"是唯一合法状态）
- 不存在 outcome commit / 结果 / provider 回执 / 账单匹配
- 时钟：`lease_expires_at`、`job.deadline_at`、`send_authority_expires_at` 均未过期

**这些校验都在写入之前，且失败即抛错。** 所以 Q32 的接线不需要重复实现它们——只需要保证写到入口时这些前提成立。

---

## 3. 待 owner 决定的三条取得路径

这是 Q32 的实质内容。

### Q1 — 已认证的 F 如何到达写入者

写入者需要的不是 F 的路径，而是 `p_binding` 这个 record：它含 `f_transport_sha256`、`origin_sha256`、`writer_binding_sha256`、`operation_receipt_*`、`post_root_sha256`、`provider_request_fingerprint`、`send_intent_receipt_bytes` 等 20 个字段。

这些字段中至少 `f_transport_sha256` 与 `origin_sha256` 必须来自**已认证的来源**，否则整个 binding 是自证的。

- [ ] 由 G1 的 relay 在交付时一并提供，写入者只读不构造（**推荐**：这样 G1 与 Q32 的信任链是连续的）
- [ ] 写入者自行从 F 文件重算（需要 F 的稳定读取事实，见 `StableReadFactsV1`）
- [ ] 其他

**注意：** 若选第二项，写入者必须能访问 F 目录，这与"受限写入者"的最小权限原则冲突。

### Q2 — 授权租户如何确定

**核实更正（2026-11-24）：函数虽是 `SECURITY INVOKER` 且自身不查 `app.tenant_id`，但它在 `sql:39` 调用的 `lock_issued_consumption_source_v1` 有这道检查：**

```
IF nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant
   OR p_tenant IS NULL THEN
    RAISE EXCEPTION ... 'O20_CONSUMPTION_TENANT_REQUIRED'
```

（`staged-o20-consume-locks.sql:33–35`）

该锁函数以 `p_binding.tenant_id` 作为 `p_tenant` 传入。**因此跨租户写入在写入开始前即被拒绝，租户校验是存在的，不是缺口。**

本文件的初版曾判断此处存在安全缺口，该判断错误，已撤回。

剩下的真实问题只有一个：`p_binding.tenant_id` 由谁决定。

- [ ] 由包装函数从会话上下文读取，不接受调用方传入（**推荐**）
- [ ] 由调用方传入，由锁函数按上述机制核对（**现状即如此**，已被隔离测试覆盖）
- [ ] 其他

### Q3 — 原调用锁如何获得

`sql:39` 调 `lock_issued_consumption_source_v1`，以 `p_binding` 的四个字段为键取得 `FOR UPDATE OF i` 的锁（见 `staged-o20-consume-locks.sql`）。

- [ ] 包装函数直接调用，锁的生命周期与事务一致（**推荐**）
- [ ] 调用方先单独加锁，再调写入（需要额外的锁传递机制，PostgreSQL 无此原语）
- [ ] 其他

**推荐第一项，因为第二项在 PostgreSQL 中不可实现**——行锁绑定在事务上，无法跨调用传递。

---

## 4. 权限集合：两个不同对象，不是矛盾

**核实更正（2026-11-24）。** 初版拿 `BUNDLE-r1.md` §6 的"21 个字段"与四写统计的 34 列对比，判定为矛盾。**这是分类错误**——两者指的不是同一个表。

### 4.1 `21` 的来源

`21` 是 `dayu_platform.model_provider_request_receipts` 的 INSERT 列集，定义在 `dayu/investment/storage/_provider_lifecycle_receipts.py:128–135`：

```
tenant_id, invocation_id, invocation_version, intent_sha256,
request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
occurred_at
```

逐项计数为 21。它是 O20 生命周期回执导入路径所需的列级 INSERT 授权（`test_b0_preal_install_draft.py:313,328` 授予后即时撤销）。

### 4.2 `34` 的来源

是 §2.2 四写触及的列数：

| 表 | 操作 | 列数 |
|---|---|---|
| `agent_run_correlations` | UPDATE | 3 |
| `agent_research_invocations` | UPDATE | 2 |
| `agent_research_invocation_events` | INSERT | 9 |
| `bindings_v1` | INSERT | 20 |

### 4.3 正确结论

两者属于 Q32 链上的**不同环节**：

- 21 列 = 回执导入（`model_provider_request_receipts`）
- 34 列 = 消费首写（四写）

**不矛盾，无需修正任何数字。** 但需要 owner 明确一件事：

**Q32 的完整权限面是这两组之和吗？** 若回执导入属于 Q32 事务的一部分，则写入者的最小权限集合必须同时覆盖 34 + 21，且两者的授予与撤销时机不同（21 列在插入事务内授予并撤销，见 BUNDLE §6）。

- [ ] 回执导入与消费首写在同一个事务内 → 权限面为并集
- [ ] 两者分离，各自独立授权
- [ ] 其他

---

## 5. 可验收断言（草案）

| # | 断言 |
|---|---|
| Q32-P1 | 独立 LOGIN 角色直接调用写入器被拒（`42501`），除非经包装函数 |
| Q32-P2 | 包装函数由 `dayu_platform_function_owner` 拥有，且 `prosecdef = true` |
| Q32-P3 | 写入者仅持有 §4 列明的最小列级权限，无表级 INSERT/UPDATE |
| Q32-P4 | 默认权限下首次写入返回 `42501`，且不留残留 |
| Q32-P5 | 授权后首写成功；撤销后再次调用被拒 |
| Q32-P6 | 同输入连续两次调用，第二次因事件已存在被拒（幂等由 `B1_SCOPE_DENIED` 或前置校验承担） |
| Q32-P7 | `p_binding.tenant_id` 与 `app.tenant_id` 不一致时，不得产生跨租户写入 |
| Q32-P8 | 提交后断开连接、注入确认丢失，新连接用默认权限可精确重放（已验证，见 BUNDLE §6） |
| Q32-P9 | 另一租户只能读到签发事件，读不到消费绑定 |
| Q32-P10 | 写入器无法构造 `p_binding` 的 `f_transport_sha256` / `origin_sha256`（必须来自 Q1 选定的来源） |

Q32-P10 是这份契约的核心安全属性——**如果写入者能自造这两个摘要，整个来源证明链就是自证的**。

---

## 6. 与其他门的依赖

| 门 | 关系 |
|---|---|
| G1 | Q1 的答案决定 Q32 能否复用 G1 的交付通道。**若选"写入者自算"，G1 的来源证明对 Q32 无效** |
| G3 | 包装函数属主、写入者角色、权限集合都属部署身份的一部分，须在 G3 签收范围内 |
| S2 | 仍 `BLOCKED`；Q32 接线是 S2 的一部分，不能单独放行 |

---

## 7. 本文件明确不做的事

- 不写 SQL、不改任何受保护文件
- 不声称 §2.1 的推论已获确认（待 owner 核实）
- 不解决 §4 的 21 vs 34 差异（待核对）
- 不代替 owner 回答 Q1–Q3
- 不解除 S2

---

## 8. 已撤回的一项判断

初版 §8 曾提出"写入器不校验 `app.tenant_id`，可能构成跨租户写入缺口，建议 owner 优先裁定"。

**该判断错误，已撤回。** 核实过程：

| 检查 | 结果 |
|---|---|
| `consume_issued_send_authority_v1` 自身是否检查 `app.tenant_id` | 否 |
| 它是否在其他地方间接检查 | **是**。`sql:39` 调用 `lock_issued_consumption_source_v1` |
| 该函数是否检查 | **是**。`staged-o20-consume-locks.sql:33–35` 比较 `app.tenant_id` 与 `p_tenant`，不符或为 NULL 即 `42501 / O20_CONSUMPTION_TENANT_REQUIRED` |
| 传入的 `p_tenant` 来自哪里 | `p_binding.tenant_id` |

所以跨租户写入在四写开始前就被拒绝。**租户边界成立。**

撤回这条的原因不是它无关紧要，而是**它会把 owner 的注意力引向一个不存在的问题，而真正的问题在 §2.1.1**——正式环境缺少进入机制。
