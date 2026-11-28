# 交接：Q32 r3 预验证 + 实现

- 交接时间：2026-11-24
- 交接方：Claude
- 接收方：Codex
- 依据合同：`q32-first-write-authorization-contract-r3.md`（状态 `DIRECTION_ACCEPTED_PENDING_IMPLEMENTATION`，owner 2026-11-24 接受方向）
- 分两阶段：**阶段 A 只做预验证，不得实现；A 的结果决定 B 能否开始**

---

## 0. 为什么分两阶段

r3 §8 列了三件**必须实测**的事。三者任一不成立，r3 的方案形态就要改，而不是硬做。

**阶段 A 结束前不得写任何生产代码。** 这是 `plan-r2.md:25` 的要求：不能用 stub 或假定填空。

---

## 1. 阶段 A：三项预验证

全部在 shadow 实例 `dayu-preal-pg` / `dayu_preal_shadow` 上进行。

连接方式：
```bash
docker exec --user postgres dayu-preal-pg psql -Xw -d dayu_preal_shadow
```

### A1 — `jsonb_populate_recordset` 对 21 列全字段赋值

**要回答：** `bytea` 与 `timestamptz` 能否从 JSONB 无损往返，编码约定是什么。

**做法：**

```sql
BEGIN;
-- 用真实表结构，不建新表
SELECT count(*) FROM pg_catalog.jsonb_populate_recordset(
    NULL::dayu_platform.model_provider_request_receipts,
    CAST('[{"tenant_id":"<真实租户 UUID>","invocation_id":"<uuid>","invocation_version":1,
            "intent_sha256":"\\x<64 hex>","raw_receipt_bytes":"\\x<hex>",
            "occurred_at":"2026-11-24T12:00:00+00:00", ... 其余列}]' AS jsonb)
);
ROLLBACK;
```

**必须逐项报告的实测值：**

| 项 | 要确认什么 |
|---|---|
| `bytea` 输入格式 | `"\x..."` hex 是否被接受；base64 是否被拒绝 |
| `timestamptz` 输入 | ISO-8601 带时区是否接受；不带时区会怎样 |
| `bigint` / `integer` | 越界时是报错还是静默 |
| 全 21 列是否都能从 JSONB 得到非 NULL 值 | 若有列必须为 NULL，记录下来 |

**判定：** 只有 21 列全部可赋值、且 `bytea` 往返字节一致，A1 才成立。

### A2 — `BEGIN ... EXCEPTION` 块与 `begin_nested()` 保存点的等效性

**要回答：** 函数内捕获唯一冲突后，外层事务是否仍可继续并被回滚。

**做法：**

```sql
BEGIN;
CREATE TEMP TABLE _probe(v int PRIMARY KEY);
INSERT INTO _probe VALUES (1);
DO $$
BEGIN
    BEGIN
        INSERT INTO _probe VALUES (1);   -- 唯一冲突
    EXCEPTION WHEN unique_violation THEN
        RAISE NOTICE 'caught';
    END;
    INSERT INTO _probe VALUES (2);       -- 块后是否还能写
END $$;
SELECT count(*) FROM _probe;             -- 期望 2
ROLLBACK;
```

**必须报告：** 块内失败后外层是否可继续写、`SELECT` 的计数、以及失败块内的写入是否已回滚（用一个"块内先 INSERT 成功再失败"的变体再测一次）。

**判定：** 若外层事务在捕获后进入 aborted 状态，A2 不成立，r3 §3 第五段必须改（改为"异常即整事务失败"，由调用方重试）。

### A3 — EXECUTE 权限的实际默认分布

**要回答：** PostgreSQL 新建函数的默认 ACL 是否包含 `PUBLIC`，以及本实例上的实际形态。

**做法：**

```sql
BEGIN;
CREATE FUNCTION dayu_platform._q32_acl_probe_v1() RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT 1';
SELECT proacl FROM pg_catalog.pg_proc
WHERE oid = 'dayu_platform._q32_acl_probe_v1'::regproc;
ROLLBACK;
```

同时读现有 SECURITY DEFINER 函数的 ACL 作为对照：

```sql
SELECT p.proname, p.proacl
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'dayu_platform' AND p.prosecdef
ORDER BY p.proname LIMIT 20;
```

**必须报告：** 新函数 `proacl` 的实际值（是否为 `{=X/owner,owner=X/owner}`），以及既有函数的 ACL 形态。

**判定：** 这决定 P15 能否成立。若不显式 `REVOKE ALL ... FROM PUBLIC`，默认就对所有角色可执行——**P15 会直接失败**。

---

## 2. 阶段 A 的交付要求

1. 三项逐条给 `成立` / `不成立` / `BLOCKED`，附实际命令与输出
2. 所有探测都在 `BEGIN ... ROLLBACK` 内，**不留下任何对象**
3. 结束时核对：`install_ledger=1`、`organizations=2`、其余表行数与开始时一致
4. 不许写「预计」「应该」「大概」

**A 全部成立才进入 B。任一不成立，停下来报告，不要自行改造方案。**

---

## 3. 阶段 B：实现（A 通过后才开始）

### 3.1 改动范围

| 文件 | 允许的改动 |
|---|---|
| 新增迁移（`dayu/investment/storage/migrations/`） | 新建 `import_provider_lifecycle_receipts_v1` 函数 + 显式 REVOKE/GRANT |
| `dayu/investment/storage/_provider_lifecycle_receipts.py` | 删除 Python 侧 `_SOURCE` 九条校验与 `_LOCK`；改为调用新函数 |
| `tests/integration/investment/test_b0_provider_lifecycle_receipt_import.py` | 按新入口改写；保留 P1–P13 的全部断言 |
| **`docs/` 下任何文件** | **禁止改动**（由 Claude 维护） |

### 3.2 实现必须满足的条目

见 `q32-first-write-authorization-contract-r3.md` §3（六段函数体）与 §4（四处必须一并修正）：

1. `_OWNER_SCOPE` 第一条用 EXECUTE 权限替代，并加 P15 断言证明无人越权
2. 租户比较改为 `::uuid`，与 O20 口径一致
3. Python 侧九条校验**删除**，不得与 SQL 并存
4. `bytea` 编码约定按 A1 的实测结果固定

### 3.3 必须通过的断言

r3 §5 的 P1–P19。其中 **P15、P16 是本方案的核心**：

| # | 断言 | 实测方式 |
|---|---|---|
| P15 | 除 `dayu_platform_app` 外任何角色对该函数无 EXECUTE | 逐个角色 `has_function_privilege` |
| P16 | 任何角色对 `model_provider_request_receipts` 无 INSERT/UPDATE/DELETE/TRUNCATE | `has_table_privilege` 全角色矩阵 |

### 3.4 硬约束（2026-11-24 重写：按对象区分，不再一刀切）

初版把"不起新容器 / 合成写入全回滚"写成全局约束，导致三条断言无法验证。**问题在约束，不在断言。**

**按对象区分的正确口径：**

| 对象 | 允许 | 禁止 |
|---|---|---|
| **`dayu_preal_shadow` / `dayu-preal-pg`**（已登记实例） | 只读查询、行数核对、权限矩阵采集 | 任何 DDL；任何已提交的合成写入；应用新迁移 |
| **测试夹具自建的临时容器/库** | 完整安装、DDL、真实提交、丢弃 | —— |
| `docs/` | 只读 | **任何改动** |

**理由：** `dayu_preal_shadow` 是已登记、已采集锚点的证据本体，它的价值在于"未被测试污染"。而集成测试历来靠夹具自建临时实例，那条路径本来就是隔离的，禁掉它没有意义。

**新迁移只应用于临时实例，不应用于 `dayu_preal_shadow`。**

### 3.5 P9 的正确落点

P9 要求真实提交后跨连接重放。**在已登记实例上做不到**：

| 障碍 | 实测 |
|---|---|
| 源链为空 | `agent_research_invocations` / `results` / `outcome_commits` 均 0 行 |
| 提交后无法清理 | Q31 的 `staged_q31_committed_immutable` 为 `ENABLE ALWAYS`，对 `RESULT_COMMITTED` 行的 DELETE/UPDATE 无条件抛 `55000 / SHADOW_REQUEST_IMMUTABLE` |
| 无可用物理基线 | 部署目录只有元数据，无 dump |

**因此 P9 在测试夹具自建的临时实例上执行**，不在 `dayu_preal_shadow` 上执行。

其余断言（P1–P8、P10–P19）可在**事务内**构造源链后验证再 `ROLLBACK`——不可变触发器拦的是 DELETE/UPDATE，不拦 INSERT。

**关于"提交后清理"的一般口径：**

| 断言 | 允许的做法 |
|---|---|
| P1–P8、P10–P19 | 合成写入必须回滚 |
| **P9** | 在临时实例内**允许真实提交**，容器整体丢弃即可 |

**约束的本质是"已登记实例前后状态一致"，不是"从不提交"。**

### 3.5 输出要求

1. 阶段 A 三项判定
2. 若进入 B：改动文件清单 + 每个文件的实际 diff 摘要
3. P1–P19 逐条结果
4. 结束时实例状态核对
5. 明确说明：**是否仍有 Python 侧的源校验残留**（P 的一项隐含要求：不得双源）

---

## 4. 已知的环境约束

| 项 | 值 |
|---|---|
| 容器 | `dayu-preal-pg`（运行中） |
| 数据库 | `dayu_preal_shadow` |
| 连接 | `docker exec --user postgres dayu-preal-pg psql -Xw -d dayu_preal_shadow` |
| PostgreSQL | 16.14（`160014`） |
| 网络 | Docker Hub 不可达；PyPI 不可达；阿里云 PyPI 可达 |
| 虚拟环境 | 仓库根 `.venv` 已存在 |

---

## 5. 失败处置

| 失败点 | 处置 |
|---|---|
| A1 `bytea` 无法从 JSONB 往返 | 停下来报告。可能需要改函数签名为分离参数，而不是单条 JSONB |
| A2 保存点不等效 | 停下来报告。改为"异常即整事务失败" |
| A3 默认 ACL 含 PUBLIC | 正常，按方案显式 REVOKE 即可。但要**报告实测值**，不能假定 |
| B 的 P15 失败 | 立即停止。P15 不成立意味着准入不存在，方案失效 |
| B 的 P16 失败 | 立即停止。说明仍有其他路径能写这 21 列 |

**任何一步失败都先停下记录，不要重试覆盖，不要自行降级方案。**
