# Q32 — 首次写入授权入口契约（r3）

- 状态：`IMPLEMENTED_AND_ISOLATION_VERIFIED`（2026-11-24；实现与隔离验证完成，未做 P-REAL 现场验收）
- 取代：`q32-first-write-authorization-contract-r2.md`（`SUPERSEDED_BY` 本文件）
- 依据实现：`dayu/investment/storage/_provider_lifecycle_receipts.py`（:128–140、:425、:398）
- 依据 DDL：`docs/plans/shadow-execution-owner-20261114/provider-operation-c1-compat.sql:70–99`
- 性质：**建议方案 + 待裁定项。不含任何代码改动。**

---

## 0. 修订记录

### r3（2026-11-24）— r2 的候选一被实证排除，候选二被重新判定为可行

r2 §4 Q1 列了三条候选，其中：

- 候选一「连接池以 owner 身份登录」→ 与 P11 零成员关系冲突
- 候选二「`SECURITY DEFINER` 包装」→ r2 判为"**不现实**"，理由是"四段含 Python 侧解码，塞进 SQL 不现实"
- 候选三「宿主 `SET LOCAL ROLE`」→ 绕过隔离

**r3 撤回对候选二的判定。理由见 §2——解码确实留在 Python，进 SQL 的只有 INSERT。**

同时 r3 新增一条 r2 没有的候选，并**证伪**它（§1）。这条路径（长期 GRANT 给 `dayu_platform_app`）在直觉上最省事，但实测代码后不成立。

---

## 1. 新增候选 D「安装期永久 GRANT」——不成立

### 1.1 直觉上的理由

`model_provider_request_receipts` 是 append-only 回执表，`dayu_platform_app` 本来就是业务写入角色。装一次 GRANT，永久持有，省掉 Q4 的授予/撤销时序问题。P11、P18 都不用动。

### 1.2 证伪

**21 列里有三列是状态列：**

```
host_lifecycle_state, normalized_lifecycle_code, provider_operation_identity_state
```

**数据库侧唯一的守卫**是 `provider-operation-c1-compat.sql:98` 的 BEFORE INSERT 触发器，而它只做一件事：

```sql
IF ... OR pg_catalog.bpcharsend(NEW.provider_operation_identity_sha256) IS DISTINCT FROM
    pg_catalog.convert_to(pg_catalog.encode(pg_catalog.sha256(
        dayu_platform._c1_provider_operation_identity_preimage_v1(
            NEW.provider_operation_identity_state, NEW.provider_operation_id
        )
    ),'hex'),'UTF8') THEN
    RAISE EXCEPTION ... 'BILLING_PENDING_SOURCE_LINEAGE_INVALID';
```

**它校验的是哈希与 `(state, operation_id)` 自洽，不校验这个 state 是否合法，也不校验这个 invocation 是否真的已消费发送授权。**

而"必须先有已消费授权"这条，目前**只在 Python 里**（`:59–63` 的 `_O20_BINDING_PRESENT` 检查、`:99–112` 的 `_SOURCE` 九条校验）。

### 1.3 结论

> 一旦 `dayu_platform_app` 永久持有 21 列 INSERT，它就能为任意 `invocation_id` 写入任意生命周期状态，只要自洽。**"先有已消费授权"这个前置在 DB 层不存在。**

**候选 D 排除。** 攻击面不是"能不能写"，而是"能写什么"，而"能写什么"目前没有 DB 约束。

---

## 2. 候选 B「SECURITY DEFINER 包装」——重新判定为可行

### 2.1 r2 的判定错在哪

r2 说"四段含 Python 侧解码，塞进 SQL 不现实"。

**这句话把两件事混成一件：**

| 环节 | 在哪 | 能否进 SQL |
|---|---|---|
| 解码 raw F 字节 → 领域对象 | Python | **不能**，也不需要 |
| 投影 → 21 列值 | Python | **不能**，也不需要 |
| 21 列 INSERT | SQL | **本来就是 SQL** |

看实际语句（`:136–140`）：

```sql
INSERT INTO dayu_platform.model_provider_request_receipts (21 列)
SELECT 21 列
FROM pg_catalog.jsonb_populate_recordset(NULL::dayu_platform.model_provider_request_receipts, CAST(:rows AS jsonb))
```

**Python 把解码好的行集作为 JSONB 传进去，这条 INSERT 是纯 SQL。**

所以正确形态是：**解码与投影留在 Python，只有"取锁 + 校验前置 + INSERT + 回读"进 SQL 函数。**

### 2.2 收益不是"能调通"，而是"前置被 DB 强制"

| 项 | r2 现状 | 包装后 |
|---|---|---|
| 谁能写这 21 列 | 任何拿到列级 GRANT 的角色 | 只有 EXECUTE 权限者能调用，函数内以 owner 身份写 |
| "先有已消费授权" | Python 单点，绕过即失效 | 函数体内 SQL 校验，无法绕过 |
| P11 零成员关系 | 不动 | 不动 |
| P18 `o20_*` 零权限 | 不动 | 不动 |
| Q4 的 GRANT/REVOKE 时序 | 真实风险（撤权与提交错序） | **消失**，不再需要任何列级 GRANT |

最后一行是关键：Q4 这个"真实权衡"直接不存在了，因为不再需要给任何人发列权限。

---

## 3. 建议形态

```sql
CREATE FUNCTION dayu_platform.import_provider_lifecycle_receipts_v1(
    p_tenant          uuid,
    p_invocation      uuid,
    p_invocation_ver  bigint,
    p_intent_sha256   bytea,
    p_rows            jsonb
) RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
```

**函数体六段（顺序固定）：**

| 段 | 内容 | 失败时 |
|---|---|---|
| 1 会话 | `transaction_isolation='read committed'`、`transaction_read_only='off'`、`session_replication_role='origin'` | `25001 / Q32_TX_MODE` |
| 2 租户 | `current_setting('app.tenant_id',true)::uuid = p_tenant`（**注意见 §4.2**） | `42501 / Q32_TENANT_MISMATCH` |
| 3 取锁 | `SELECT ... FROM agent_research_invocations WHERE <_KEY> FOR UPDATE` | 无行 → `Q32_SOURCE_MISSING` |
| 4 前置 | r2 §2.2 第三段的九条校验，**全部搬进 SQL** | `Q32_SOURCE_INTEGRITY` |
| 5 写 | `INSERT ... jsonb_populate_recordset`，用 `BEGIN ... EXCEPTION` 块模拟保存点语义 | 唯一冲突 → `Q32_ROW_CONFLICT` |
| 6 回读 | 回读 21 列与 `p_rows` 逐字段比对 | 不一致 → `Q32_READBACK_DRIFT` |

**幂等：** 写前 `SELECT` 已存在行——相同则返回 `REPLAYED`（用返回值区分：`1`=INSERTED，`0`=REPLAYED）。

**属主：** `dayu_platform_function_owner`，与全部既有 SECURITY DEFINER 函数一致，满足 P16。

**授权：** `GRANT EXECUTE ... TO dayu_platform_app`；`REVOKE ALL ... FROM PUBLIC, dayu_platform_audit, dayu_platform_system_executor`。

### 3.1 函数属主必须先取得表权限（2026-11-24 实测新增）

**实测：`dayu_platform_function_owner` 对目标表只有读、没有写**，表所有者是 `postgres`。不补授权，函数写不进去。

**关键事实：本库的授权是列级的，不是表级的。**

这解释了为什么 `has_table_privilege(..., 'SELECT')` 对多张表返回 `false`，而实际 SELECT 却能执行——表级 ACL 里没有条目，但每一列上有 `attacl`。

六张相关表的列级授权实查：

| 表 | 列数 | 属主有 SELECT 的列 | 属主有 INSERT 的列 |
|---|---|---|---|
| `agent_research_invocations` | 59 | 59 | 0 |
| `agent_research_invocation_results` | 17 | 17 | 0 |
| `agent_run_outcome_commits` | 19 | 19 | 19 |
| `agent_research_invocation_events` | 9 | 9 | 9 |
| `agent_run_correlations` | 26 | 26 | 26 |
| **`model_provider_request_receipts`** | 21 | **21** | **0** |

**结论：读权限全部已具备，唯一缺的是目标表 21 列的 INSERT。**

安装期只需一条授权（不是每事务 GRANT/REVOKE）：

```sql
GRANT INSERT (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint,
    provider_operation_identity_state, provider_operation_id,
    provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256, occurred_at)
  ON dayu_platform.model_provider_request_receipts
  TO dayu_platform_function_owner;
```

> **不要额外 `GRANT SELECT`。** 属主对全部六张表的每一列都已有 SELECT。再发一次表级 SELECT 属于无谓扩张：现有授权是列级的，将来新增列不会被自动覆盖，而表级授权会。**保持最小授权。**

`provider_send_authority_encoder_v1(...)` 的 EXECUTE 属主已有（`proacl` 仅 `dayu_platform_function_owner=X`），无需授权。

### 3.1.1 `dayu_platform_app` 必须先能读解码输入（2026-11-24 第二次实测新增）

**r3 的一处设计缺口：** 把源前置校验搬进了 SQL，但**解码仍留在 Python**。解码需要读 C1 源数据，而 `dayu_platform_app` 对这些表的列级权限是**零**：

| 表 | 列数 | `dayu_platform_app` 有 SELECT 的列 |
|---|---|---|
| `agent_research_invocations` | 59 | **0** |
| `agent_research_invocation_results` | 17 | **0** |
| `agent_run_outcome_commits` | 19 | **0** |
| `agent_run_correlations` | 26 | **0** |
| `model_provider_request_receipts` | 21 | **0** |

实测表现：临时实例上以 `dayu_platform_app` 身份跑 Python 入口，进入新函数之前就返回
`42501 permission denied for table agent_research_invocation_results`。

**必须补一组列级 SELECT 授权给 `dayu_platform_app`。** 范围严格限定为解码实际读取的列：

```sql
-- 列清单从 _NATIVE_ISSUER / _LIFECYCLE_PROJECTION / _CONSUMED_BINDING_SOURCE 的
-- 实际 SELECT 列表与 JOIN 条件逐列枚举得出，不得用表级 GRANT 代替
GRANT SELECT (<逐列枚举>) ON dayu_platform.<该表> TO dayu_platform_app;
```

**三条限制：**

1. **只能列级，不能表级。** 本库既有授权全部是列级的，表级会覆盖将来新增的列。
2. **只授 SELECT，不授 INSERT。** 写入路径仍然唯一经过导入函数。
3. **列清单必须由实施者从代码推导并写进报告**，不得凭印象列举。这是从代码取事实，不是设计。

> **为什么不改设计而补授权：** 解码必须在 Python（要解 F 的字节格式），这是 r3 §2 的既定前提。解码需要输入，输入必须可读。补一组最小列级读权限是唯一不推翻该前提的做法。

### 3.2 RLS 会作用在函数内部

`model_provider_request_receipts` 是 `ENABLE` + `FORCE ROW LEVEL SECURITY`，只有一条策略：

```
tenant_isolation  cmd=*  permissive
USING      (NULLIF(current_setting('app.tenant_id',true),'')::uuid = tenant_id)
WITH CHECK (NULLIF(current_setting('app.tenant_id',true),'')::uuid = tenant_id)
```

**含义：** 函数内 INSERT 的 `tenant_id` 必须等于 `app.tenant_id`，否则被 `WITH CHECK` 拒绝。这与函数第 2 段的租户校验重复，但方向一致，不冲突。

**但要注意：** `FORCE` 意味着连表所有者也被过滤。函数内所有对该表的读写都必须携带正确的 `app.tenant_id`。

### 3.3 已知局限：解码路径硬编码了 B1 表名（2026-11-24 复核发现）

`_provider_lifecycle_receipts.py` 的消费绑定读取写死了 synthetic 名字：

```
:283  JOIN dayu_platform.staged_o20_consumed_send_intent_bindings_v1 AS b USING ...
:368  SELECT to_regclass('dayu_platform.staged_o20_consumed_send_intent_bindings_v1') IS NOT NULL
:372  SELECT 1 FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1
```

迁移里对应的授权块用 `to_regclass(...) IS NOT NULL` 做了守卫，因此在 P-REAL 实例（schema `o20_f_runtime`）上**该块是空操作**，而解码路径也读不到绑定。

**后果：本轮的隔离验证全部跑在 B1 形态的临时实例上。P-REAL 形态下的绑定读取路径既未验证、当前也不成立。**

这不是本轮改动引入的缺陷——名字从一开始就是这样。但它意味着 **Q32 尚不能宣称在 P-REAL 上可用**，需要单独一次 P-REAL 名称映射/读取入口的工作。

---

## 4. 必须一并修正的四处

这不是"可选优化"。四项都是包装后**必然出现**的问题，不处理会留下新缺陷。

### 4.1 `_OWNER_SCOPE` 第一条变成同义反复

`_OWNER_SCOPE` 第一条是 `current_user='dayu_platform_function_owner'`。

**在 SECURITY DEFINER 函数内，`current_user` 恒等于函数属主**，这条永远为真，失去意义。

**处置：** 用 `EXECUTE` 权限本身代替这条检查——**能调用就已经证明**。但必须同时加一条断言，证明"除 `dayu_platform_app` 外无人有 EXECUTE"（见 P15）。**否则删掉第一条等于删掉准入。**

### 4.2 租户比较语义与 O20 不一致

| 子系 | 比较方式 | 大小写 |
|---|---|---|
| O20 恢复函数 | `current_setting('app.tenant_id',true)::uuid = tenant_id` | **不敏感** |
| Q32 `_OWNER_SCOPE` | `current_setting('app.tenant_id',true) = CAST(:tenant AS text)` | **敏感** |

同一个 GUC 以大写形式注入时：O20 通过，Q32 拒绝。**这是两套子系统之间的真实不一致**，包装时必须统一为 `::uuid` 比较，与 P-REAL P6 的订正口径一致。

### 4.3 前置检查不能双份

九条校验搬进 SQL 后，**Python 侧的 `_SOURCE` 必须删除**，不能保留。

理由：两套实现必然漂移，而漂移时以哪套为准没有定义。`plan-r2.md:25` 对"两套真源"的禁止适用于此。

### 4.4 `bytea` 与 JSONB 的往返约定（已实测更正）

**r3 初稿写"各 `*_sha256` 都是 `bytea`"，实测为错。**

`information_schema` 实查结果：21 列中**只有 `raw_receipt_bytes` 是 `bytea`**。八个摘要列（`intent_sha256` / `adapter_sha256` / `host_manifest_root_sha256` / `sink_key_sha256` / `binding_fingerprint` / `authority_fingerprint` / `provider_operation_identity_sha256` / `receipt_sha256`）是 `character(64)` 的十六进制文本。

**因此编码约定只覆盖一列：**

| 列 | JSONB 形态 |
|---|---|
| `raw_receipt_bytes` | 字符串，`\x` + hex（JSON 中写为 `"\\x…"`） |
| 八个摘要列 | 直接 64 字符 hex 字符串 |
| `occurred_at` | ISO-8601 带时区 |

**实测往返：** `\x00015c7f80ff4142` → 读回 `00015c7f80ff4142`，8 字节无损。

**必须遵守的一条：`bytea` 转换不做内容校验。**

| 输入 | 结果 |
|---|---|
| `"AAEAAQ=="` | **被接受**，存为 ASCII 字节 `4141454141513d3d` |
| `"\x000"` | 拒绝，`22023` odd number of digits |

任何字符串都会成为字节。**`receipt_sha256` 与 `raw_receipt_bytes` 的一致性必须显式比较，不能指望类型转换拦住。**

### 4.5 保存点语义（已实测，风险解除）

**实测成立。** `BEGIN … EXCEPTION WHEN unique_violation` 块：

- 捕获后外层事务未进入 aborted，仍可继续写
- `pg_current_xact_id` 前后相同（同一事务）
- 块内失败前的写入被回滚
- 块后写入生效

**可等效 `begin_nested()` 保存点。** §3 第五段无需改为"异常即整事务失败"。**但仍须在实现后重测一次**——本次是用临时表验证的通用语义，不是对本函数的验证。

---

## 5. 新增断言（提议 P14–P18）

现有 P1–P13 保留（P1 的措辞需按 §4.1 调整）。

| # | 断言 |
|---|---|
| P14 | 导入函数为 `SECURITY DEFINER`，`proowner = 'dayu_platform_function_owner'`，`proconfig` 含 `search_path` 与 `row_security=on` |
| **P15** | **`pg_proc.proacl` 的授权主体恰好是 `{dayu_platform_function_owner, dayu_platform_app}`**，即仅属主与业务写入角色有 `EXECUTE`。不得含 `=X/`（PUBLIC 已撤销）。行为面：以 `dayu_platform_audit` 调用必须返回 `42501` |
| **P16** | **`pg_attribute.attacl` 中，该表 21 列上带 INSERT 位的授权主体只有 `dayu_platform_function_owner`**；`relacl` 中不含 `dayu_platform_app` 的任何写位。行为面：以 `dayu_platform_app` 实测 INSERT 必须返回 `42501` |
| P17 | `p_tenant` 与 `app.tenant_id` 不等（**按 `::uuid` 比较，大小写不敏感**）时拒绝，且不产生写入 |
| P18 | 源前置不满足（`send_authority_state != 'CONSUMED'`、`host_outcome != 'RESULT_COMMITTED'`、`consumption_disposition != 'USABLE'` 等任一）时拒绝，且不产生写入 |
| P19 | 非 `read committed` / 只读事务中调用时返回 `25001 / Q32_TX_MODE` |

**P15 / P16 的口径（2026-11-24 实测更正）**

初稿写"任何角色均无写权限"，**不成立**：

| 事实 | 实测值 |
|---|---|
| 表所有者 | `postgres`（超级用户天然可写） |
| 表 ACL | `{postgres=arwdDxt/postgres, dayu_platform_audit=r/postgres}` |
| `dayu_platform_function_owner` 的 INSERT | **无**，实测 `42501 permission denied` |
| `dayu_platform_function_owner` 的成员关系 | `pg_auth_members` 零行；非 `pg_read_all_data` / `pg_write_all_data` |

**所以 SECURITY DEFINER 函数当前根本写不进去，必须先显式授权。** 授权不削弱 P16——授权对象是一个 NOLOGIN、零成员关系、七属性全否的角色，它只能经 SECURITY DEFINER 函数行使该权限。

**P16 因此表述为"写权限唯一归属于不可登录的属主"，而不是"无人有写权限"。** 后者在与 PostgreSQL 的超级用户模型下不可能成立。

---

## 6. 对 r2 Q1–Q5 的影响

| 项 | r2 状态 | r3 后 |
|---|---|---|
| **Q1 owner 身份** | 无推荐，四条候选 | **解决**。函数属主即 owner，无人以 owner 登录，P11 不动 |
| Q2 已认证 F 来源 | 待定 | **不变**，仍待定（G1 交付通道） |
| Q3 `app.tenant_id` 注入 | 推荐宿主注入 | **不变**，仍是必要条件。函数内按 `::uuid` 校验 |
| **Q4 21 列授权时机** | 真实权衡 | **消失**。不再有列级 GRANT |
| Q5 谁提交 | 推荐调用方提交 | **不变**，但语义简化：函数不自行提交，异常即整事务失败 |

**Q1 与 Q4 一起消失**，这是包装方案最大的收益。

---

## 7. 代价（不隐瞒）

| # | 代价 | 量级 |
|---|---|---|
| 1 | 新增一个 SECURITY DEFINER 函数 + 一条触发器级断言 | 一份 SQL + 一个迁移 |
| 2 | 九条前置校验从 Python 搬到 SQL，并删除 Python 版本 | 改写 + 重测 |
| 3 | `bytea`/JSONB 编码约定需定义并强制 | 小 |
| 4 | 保存点语义差异需实测确认 | 一次实验 |
| 5 | 原先由 Python 计算的 `expected_host` 比对**仍留在 Python**，不受影响 | 无 |

**第 5 条要说明白：** 包装方案只把"取锁 + 前置 + 写"搬进 SQL，**F 来源认证（Q2）仍在 Python**，仍然待定。包装不解决 Q2。

---

## 8. 实施前必须验证的三件事（**已于 2026-11-24 实测完成**）

| # | 项 | 实测结论 |
|---|---|---|
| 1 | `jsonb_populate_recordset` 对 21 列全字段赋值 | **成立**。8 字节 bytea 无损往返；摘要列实为 `character(64)` 而非 bytea（见 §4.4） |
| 2 | `BEGIN … EXCEPTION` 块与 `begin_nested()` 等效 | **成立**。捕获后同一事务可继续，块内写入已回滚（见 §4.5） |
| 3 | 新建函数默认 ACL | **`proacl = NULL`，即默认 `EXECUTE TO PUBLIC`**。既有 454 个 SECURITY DEFINER 函数全部已显式收权；新函数必须 `REVOKE ALL … FROM PUBLIC`，否则 P15 不成立 |

证据：`workspace/tmp/q32-r3-precheck-claude-20261124/report.md`（脚本 `a1.sql` / `a1b.sql` / `a2a3.sql`）

**三项全部成立，可进入实现。** 实现时另须满足：不依赖 `bytea` 转换做内容校验（§4.4）。

---

## 9. 本文件不做的事

- 不写代码、不改任何受保护文件
- 不声称 Q1/Q4 已裁定——**这是建议，须 owner 接受后才生效**
- 不解决 Q2（F 来源认证）
- 不解除 S2
- 不给"预计""应该""大概"的结论——§8 三项是必须实测的，未实测前不成立

---

## 10. 与 r2 的关系

| r2 内容 | r3 处置 |
|---|---|
| §2.1 两个入口不等价 | **保留**，仍有效 |
| §2.2 四段流程 | 各段含义保留，执行位置改变（第一/二/三段进 SQL，第四段部分进 SQL） |
| §2.3 21 列清单 | **保留**，逐字一致 |
| §3 正式入口不存在 | **保留**，仍是事实 |
| §4 Q1 三条候选 | **改写**：候选二重新判定为可行并推荐；新增候选 D 并证伪 |
| §4 Q4 | **消失** |
| §5 P1–P13 | 保留；P1 按 §4.1 调整；新增 P14–P19 |
