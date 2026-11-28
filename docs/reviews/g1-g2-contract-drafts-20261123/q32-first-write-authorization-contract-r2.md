# Q32 — 首次写入授权入口契约（r2）

- 状态：`DRAFT_PENDING_OWNER_ACCEPTANCE`
- 取代：`q32-first-write-authorization-contract-r1.md`（`SUPERSEDED_BY` 本文件）
- 依据实现：`dayu/investment/storage/_provider_lifecycle_receipts.py`（全文已读）
- 对应验收项：`SHADOW-ACCEPTANCE-R2.md` §3 第三项
- 性质：定义"受限写入者如何取得已认证的 F、授权租户和原调用锁"。**不含任何代码改动。**

---

## 0. 修订记录

### r2（2026-11-24）— 撤回 r1 的对象误认

r1 把 **O20 四写函数** `consume_issued_send_authority_v1` 当成了 Q32 入口。**这是错的。**

Q32 是**provider 生命周期回执导入**，入口在 `_provider_lifecycle_receipts.py:425` 与 `:398`，是 Python 函数；写入对象是 `dayu_platform.model_provider_request_receipts` 的 21 列。O20 四写写的是另外四张表，属于首次写入**之前**的消费环节。

连带撤回 r1 的另外两条：

| r1 的错误说法 | 事实 |
|---|---|
| "四个消费文件全部 `SECURITY INVOKER`" | 假。`staged-o20-consumed-send-intent-binding.sql:78` 是 `SECURITY DEFINER` |
| "租户校验只在 `lock_issued_consumption_source_v1`" | 与 Q32 无关。Q32 自己的 `_OWNER_SCOPE` 直接比较 `app.tenant_id` |

r1 中"正式环境缺少进入机制"的**方向**仍成立，但对象与理由都要重写（见 §4）。

---

## 1. Q32 是什么

Q32 = 把原 C1 的成功结果，转换为 21 列 provider 生命周期回执，写入 `dayu_platform.model_provider_request_receipts`。

它发生在 O20 消费**之后**。两条链的关系：

```
O20：签发 → 四写（含 ordinal 2 的 DISPATCHED 事件）
  ↓
C1：原结果提交（agent_run_outcome_commits + agent_research_invocation_results）
  ↓
Q32：21 列回执导入 ← 本节范围
```

---

## 2. 真实结构

### 2.1 两个入口

| 入口 | 位置 | 用途 |
|---|---|---|
| `import_success_provider_lifecycle_receipts(conn, tenant, invocation, version, intent_sha256)` | `:425` | 从 C1 成功结果直接导入 |
| `import_verified_o20_provider_lifecycle_receipts_v1(conn, evidence, expected_host, *, max_q30_bytes)` | `:398` | 先核验 O20 证据与 Host 投影，再导入 |

两者都汇入 `_write_locked_provider_lifecycle_receipts`。

**两者不等价，不能互换。** 直接入口在取锁读源之后额外检查 O20 消费绑定是否已存在：

```python
if conn.execute(_O20_BINDING_INSTALLED).scalar_one() and \
   conn.execute(_O20_BINDING_PRESENT, {...}).scalar_one():
    raise ProviderLifecycleSourceError(_ERROR)
```

（`:433–440`）

**含义：** 一旦该 invocation 已走过 O20 消费，直接入口必然拒绝，**必须**改走 verified 入口。对本项目而言 O20 是必经环节，因此**实际生产路径只有 verified 入口可用**。直接入口只适用于未发生 O20 消费的历史数据。

> 核实更正（2026-11-24，第二轮 Codex 复核发现）：初版把两个入口并列描述为"直接导入 / 先核验再导入"，未说明前者在 O20 已消费时会被拒绝，会误导接线者选择错误入口。

### 2.2 四段流程

**第一段：准入**

```python
_OWNER_SCOPE = """
    current_user='dayu_platform_function_owner'
    AND current_setting('app.tenant_id',true)=CAST(:tenant AS text)
    AND current_setting('session_replication_role')='origin'
    AND current_setting('transaction_read_only')='off'
    AND current_setting('transaction_isolation')='read committed'
"""
```

五条全部必须成立。**注意第二条：`app.tenant_id` 必须逐字等于传入的 tenant。** 这是 Q32 自己的租户校验，不依赖任何锁函数。

**第二段：取锁**

```python
_LOCK = """
    SELECT pg_current_xact_id()::text
    FROM (SELECT i.invocation_id FROM dayu_platform.agent_research_invocations i
          WHERE {_KEY} FOR UPDATE) AS locked
"""
```

`_KEY` = `tenant_id, invocation_id, invocation_version, intent_sha256` 四字段。返回事务 ID 字符串。

**第三段：读源**

`_SOURCE` 在持锁事务内读取并交叉校验：

- `i.role='PRIMARY'`
- `i.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED')`
- `a.send_authority_state='CONSUMED'`
- `i.authority_sink_key_sha256 = i.sink_key_sha256`
- `r.host_outcome='RESULT_COMMITTED'`
- `r.consumption_disposition='USABLE'`
- `q.host_outcome = r.host_outcome` 且 `r.result_bytes = q.result_document_bytes`
- **`pg_current_xact_id_if_assigned()::text = :transaction_id`** —— 证明锁仍在同一事务中

最后一条是关键：它把"读取"绑定到"刚才那把锁"，防止中间换事务。

**第四段：写**

```python
existing = conn.execute(_READ, keys)      # 先查
if existing:
    if existing != expected: raise         # 漂移 → 拒绝
    return REPLAYED                        # 相同 → 幂等返回
with conn.begin_nested():                  # 否则插入
    conn.execute(_INSERT, ...)             # 21 列
    if conn.execute(_READ, keys) != expected: raise   # 回读校验
    return INSERTED
```

**确定性：** 同样的 C1 输入必然产生同样的 21 列。`REPLAYED` 与 `INSERTED` 的区分只反映"是否已存在"，不反映内容差异。

**`INSERTED` 不等于已提交。** 插入只用了 `begin_nested()` 保存点（`:477–482`），外层事务仍可回滚。现有测试就覆盖了"返回 `INSERTED` 之后回滚"（`test_b0_provider_lifecycle_receipt_import.py:114–124`）。

因此返回值只描述**当前事务内的结果**，不构成持久化承诺。持久化由调用方的事务提交决定，而当前没有任何契约规定谁负责提交——见 §4 Q5。

### 2.3 21 列的准确来源

`_INSERT_COLUMNS`（`:128–135`），逐项计数为 21：

```
tenant_id, invocation_id, invocation_version, intent_sha256,
request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
occurred_at
```

---

## 3. 当前状态：正式入口不存在

| 检查 | 结果 |
|---|---|
| 生产代码中的调用方 | **无**。`grep` 全仓，调用方全部在 `tests/integration/investment/` |
| 测试如何满足 `current_user` 约束 | `SET LOCAL ROLE dayu_platform_function_owner` |
| 测试连接的权限 | bootstrap 超级用户 |

**因此：Q32 的实现完整，但没有任何生产路径能调用它。**

这与 `SHADOW-ACCEPTANCE-R2.md` §3 的表述一致："合成夹具允许精确列级首写，正式调用路径当前仅有待签收草案。"

### 3.1 与 r1 的差别

r1 说"必须新建 `SECURITY DEFINER` 包装函数"。**这个结论不准确**——Q32 是 Python，不需要 SQL 包装。

真正的缺口是：**谁以 `dayu_platform_function_owner` 身份持有这个连接。**

三条可选路径（见 §4 Q4）。

---

## 4. 待 owner 决定

### Q1 — owner 身份如何建立

`_OWNER_SCOPE` 要求 `current_user='dayu_platform_function_owner'`，该角色 NOLOGIN、零成员关系。

- [ ] **连接池以 owner 身份登录** —— 需要一个能登录的成员角色，与"零成员关系"冲突，需修订 P11
- [ ] **由一个 `SECURITY DEFINER` SQL 函数包装整个四段流程** —— 但四段含 Python 侧的 C1 解码与投影，塞进 SQL 不现实
- [ ] **由宿主进程 `SET LOCAL ROLE`** —— 宿主需持有能 `SET ROLE` 的高权限连接，等于绕过隔离
- [ ] 其他（请写明）

**这一项是必要条件，但不是唯一条件。** 建立 owner 身份之后，默认权限仍会让首写返回 `42501`（见 Q4）；F 来源认证（Q2）与可信租户注入（Q3）同样缺一不可。

> 核实更正（2026-11-24，第二轮 Codex 复核发现）：初版称"这一项是 Q32 的唯一硬阻塞"，**过强**。四个待决项都是必要条件，只是风险类型不同。

### Q2 — 已认证的 F 如何到达写入者

`import_verified_o20_provider_lifecycle_receipts_v1` 接收 `evidence: O20RecoveryEvidenceV1` 与 `expected_host: ConsumedSendIntentHostCaptureV1`，其 docstring 明写"调用方负责 F 来源认证"。

- [ ] 由 G1 的 relay 交付时一并提供，Q32 只校验不构造（**推荐**：G1 与 Q32 的信任链连续）
- [ ] Q32 调用方自行从 F 重算（需 F 稳定读取事实）
- [ ] 其他

**这一项还缺一层，必须一并回答：`expected_host` 由谁从已认证的 F 导出。**

verified 导入器**自己不读 F**——它只把传入的 `expected_host` 与数据库证据比对。所以：

| 需要回答 | 为什么 |
|---|---|
| 谁按业务父键取得已认证的 F | 否则 `evidence` 的来源无法约束 |
| 谁从该 F 导出 `expected_host` | 否则投影可能来自别处 |
| 如何保证 `expected_host` 与 `evidence` 指向**同一份原件** | 否则两者各自可信但互不对应，比对失去意义 |

可复用的读取与比较边界：`_o20_consumed_send_intent_binding.py:320–338`、`o20_recovery_comparison.py:96–113`。

> 核实更正（2026-11-24，第二轮 Codex 复核发现）：初版只问了"F 从哪来"，未问"投影从哪来"，而受访函数恰恰不读 F。

### Q3 — 授权租户由谁决定

`app.tenant_id` 与 `:tenant` 必须逐字相等（`_OWNER_SCOPE` 第二条）。但**谁设置 `app.tenant_id`** 未定义。

- [ ] 由宿主在事务开头 `SET LOCAL app.tenant_id`，Q32 只读取校验（**推荐**）
- [ ] 由 Q32 调用方传入并设置
- [ ] 其他

**必须显式回答：** `app.tenant_id` 是否可能来自请求体原样转发的字段？若是，则租户校验退化为自证。`preal-install-sql-decisions-r1.md:180–185` 已要求宿主注入、禁止原样转发，本项应与该决定一致。

### Q4 — 21 列授权何时授予

隔离测试的做法是：插入事务内 `GRANT INSERT (21 列)`，随后立即 `REVOKE`。

- [ ] 沿用该模式（每次导入一次授予/撤销）
- [ ] 长期持有列级 INSERT 权限
- [ ] 其他

**注意：** 长期持有会扩大攻击面；每次授予会增加失败点。这是真实权衡，不是形式选择。

**还缺两个问题，同属本项：**

| 需要回答 | 为什么不能省略 |
|---|---|
| 谁有权执行 `GRANT` / `REVOKE` | 授予者本身必须是高权限角色，与 Q1 的身份约束相互牵连 |
| 撤权与提交的先后关系 | 若在提交前撤权，事务回滚时权限状态如何恢复；若在提交后撤权，中途失败会遗留权限 |

隔离测试的做法是：管理员授权 → 切换 owner 执行 → 恢复管理员身份 → 撤权（`test_b0_preal_install_draft.py:300–329`）。这个顺序是否适用于生产，需要 owner 明确。

### Q5 — 谁负责提交，以及提交确认丢失后如何重试

`INSERTED` 只表示保存点内插入成功（§2.2 末段），**不表示已提交**。当前没有任何契约规定：

- 谁持有事务直到 `COMMIT`
- 何时可以向调用方报告"写入完成"
- 提交确认丢失时，重试的判据是什么

- [ ] 由 Q32 调用方持有事务并提交，`INSERTED` 只作为中间结果上报（**推荐**：与现有 docstring"调用方保持同一事务直到提交"一致）
- [ ] 由 Q32 内部提交
- [ ] 其他

**重试判据建议：** 以 `REPLAYED` 为幂等证据——提交确认丢失后重新调用，若返回 `REPLAYED` 且内容逐字一致，即可确认前次已持久化。该路径已被 `test_b0_provider_lifecycle_receipt_import.py` 覆盖，但需 owner 确认它足以作为生产重试依据。

> 本项由 2026-11-24 第二轮 Codex 复核提出。初版四个待决项里没有它，而它恰恰是"首写到底算不算成功"的定义问题。

---

## 5. 可验收断言（草案）

| # | 断言 |
|---|---|
| P1 | `_OWNER_SCOPE` 五条任一不成立时，`_ADMIT` 的求值结果不是 `TRUE`（可能是 `FALSE` 或 SQL `NULL`），调用方以 `is not True` 拒绝并抛 `ProviderLifecycleSourceError` |
| P2 | `app.tenant_id` 与传入 tenant 不一致时被拒，且不产生任何写入 |
| P3 | 锁在事务内取得，且 `_SOURCE` 的 `pg_current_xact_id_if_assigned()` 校验使其无法跨事务 |
| P4 | `consumption_disposition != 'USABLE'` 时读不到源 |
| P5 | 默认权限下首写返回 `42501`，无残留 |
| P6 | 授予 21 列后首写成功，返回 `INSERTED` |
| P7 | 同输入二次调用返回 `REPLAYED`，内容逐字相同 |
| P8 | 已存在行与重算结果不一致时拒绝，不覆盖 |
| P9 | 提交后断开、确认丢失，新连接以默认权限可精确重放 |
| P10 | 回执行数是 C1 生命周期条目数，不是固定值 |
| P11 | 另一租户读不到该租户的回执行 |
| P12 | O20 消费绑定已存在时，直接入口必然拒绝，强制改走 verified 入口 |
| P13 | 返回 `INSERTED` 后外层回滚，表中不留行（证明 `INSERTED` 不等于已提交） |

P2、P10 是 r1 遗漏；P12、P13 由第二轮复核补充。

> P1 的更正（2026-11-24）：初版写"`_ADMIT` 返回 false"，不准确。`app.tenant_id` 未设置时表达式可能返回 `NULL`，代码用 `is not True` 统一拒绝。拒绝行为无误，但断言必须覆盖 `NULL` 这一支。

---

## 6. 与其他门的依赖

| 门 | 关系 |
|---|---|
| G1 | Q2 的答案决定 Q32 能否复用 G1 交付通道。若选"写入者自算"，G1 的来源证明对 Q32 无效 |
| G3 | Q1 的 owner 身份、Q4 的权限集合与授权执行主体、Q5 的事务归属，均属部署身份，须在 G3 签收范围内 |
| S2 | 仍 `BLOCKED`。Q32 接线是 S2 的一部分，不能单独放行 |

---

## 7. 本文件不做的事

- 不写代码、不改任何受保护文件
- 不解决 Q1–Q5 中的任何一项——五项都是必要条件，须 owner 逐项裁定
- 不声称 Q32 已可在生产环境调用
- 不解除 S2

---

## 8. r1 已撤回的三项判断

| # | r1 的说法 | 撤回理由 |
|---|---|---|
| 1 | Q32 入口是 `consume_issued_send_authority_v1` | 那是 O20 四写。Q32 写 21 列回执 |
| 2 | "四个消费文件全 INVOKER" | `staged-o20-consumed-send-intent-binding.sql:78` 是 `DEFINER` |
| 3 | "租户校验只在 O20 锁函数" | Q32 的 `_OWNER_SCOPE` 自己比较 `app.tenant_id` |

第 1 项由 Codex 于 2026-11-24 的只读复核发现。保留本节是为了让后续读者知道：r1 不可作为依据。
