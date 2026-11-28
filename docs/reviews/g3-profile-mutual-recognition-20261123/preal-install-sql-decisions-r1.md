# P-REAL 安装 SQL 决策推荐（r1）

- 状态：`RECOMMENDATIONS_PENDING_OWNER_CONFIRMATION`
- 服务对象：`preal-install-sql-requirements-r1.md` 的 I16–I27，以及 `preal-definition-r2.md` §9-4/9-5/9-6
- 性质：推荐值与理由。owner 逐项确认后才成为规范。

---

## 0. 先更正一处夸大

`preal-install-sql-requirements-r1.md` §2.1 写的是"选一库多 tenant 等于重写第 C 区块"。**这个说法过头了。**

重新逐行核对后，改成多 tenant 的实际改动是 **6 处**：

| 行 | 现在 | 改为 |
|---|---|---|
| :86 | `singleton boolean NOT NULL CHECK (singleton IS TRUE)` | 删该列 |
| :103 | `PRIMARY KEY (singleton)` | `PRIMARY KEY (tenant_id)` |
| :107 | `UNIQUE (installation_id)` | **删除**（同一部署的 N 个租户共用一个 `installation_id`，全局唯一会使第二个租户注册失败） |
| :256 | `WHERE l.singleton AND …` | 去掉 `l.singleton AND` |
| :306 | `PERFORM l.singleton FROM …` | 改为 `PERFORM l.tenant_id FROM …` |
| :437 | `GRANT UPDATE (singleton)` | `GRANT UPDATE (tenant_id)` |

> **r1.1 更正（2026-11-24，Codex 复核发现）：** 初版列了 5 处，遗漏 `UNIQUE (installation_id)` 的删除与 `PERFORM l.singleton` 的替换。**仅照初版实施会留下已删除列的引用，并使第二个租户注册失败。** 以 `preal-install/BUNDLE-r1.md` §3.2 为准。

其余结构本来就是按 tenant 切分的：`admissions` / `recovery_scopes` / `recovery_revocations` 的主键与唯一约束都含 `tenant_id`，RLS 策略 `tenant_read` / `tenant_lock` 也已经按 `app.tenant_id` 过滤。`_read_registration_v1` 的租户限定来自与 `recovery_scopes` 的 join，不依赖 `singleton`。

**结论修正：多 tenant 是低成本选项，不是重写。**

---

## 1. 结构类决策（I16–I18）

### I16 — 多 tenant

**推荐：一库多 tenant。**

理由三条：

1. `dayu_platform` 的业务表本身带 `tenant_id`（`agent_research_invocations`、`agent_run_correlations`、`model_budget_accounts` 等，sql:313–336 全都在用），平台侧已经是多 tenant 模型。让账本保持单 tenant 会造成"平台有 N 个租户，账本却只承认 1 个"的自相矛盾。
2. 改动量小（见 §0），而"一 tenant 一库"需要 N 份实例、N 份连接配置、N 次升级，运维成本随租户线性增长。
3. 隔离强度由 P1–P18 保证，不依赖库的物理数量。账本按 tenant 一行，`deny_change` 触发器仍然让每一行装完即不可变。

**代价：** 失去"物理上完全分离"这一层；跨租户查询如果代码写错，防护只剩 RLS 与 `app.tenant_id` 检查。

### I16.1 — 副带问题：`GRANT UPDATE (singleton)` 的作用

B1 在 sql:437 单独授予 `UPDATE (singleton)` 列权限，而不是表级 UPDATE。全脚本唯一的行锁点是 `lock_` 的 `FOR SHARE OF l`（sql:308）。

**我的判断：这列授权是为该行锁服务的**（PostgreSQL 的锁定子句需要表或列上的写权限）。若 `singleton` 列被删除而授权不跟着迁移，`lock_` 可能在首次调用时抛权限错误——这是安装后才会暴露的故障，静态检查发现不了。

**推荐：改成 `PRIMARY KEY (tenant_id)` 后，把授权改为 `GRANT UPDATE (tenant_id) ON o20_f_runtime.install_ledger TO dayu_platform_function_owner;`，并在部署验收里加一条"调用一次 `lock_` 必须成功"的冒烟测试。**

> 这一条请 owner 让实施方在真实实例上实测确认，不要按我的推断直接落地。我无法在本机验证 PostgreSQL 对 `FOR SHARE` 的确切权限要求。

### I17 — 函数体摘要钉死：保留

**推荐：保留，并按 P-REAL 自己的依赖集重新出具摘要。**

理由：

- 这六条摘要（sql:23–55）回答的是"我依赖的平台函数确实是我审计过的那一版"。删掉它，这个主张就退化成一则注释。
- 摘要算的是 `prosrc`，任何改动都会让安装失败——在 append-only 账本上加装"平台变更必须走一次显式重新签发"的闸门，是这类系统的正常代价，不是缺陷。
- 安装脚本本就是一次性产物，它拒绝在陌生平台上运行恰好是期望行为。

**代价：** 平台侧重构那几个函数必须同步改安装脚本的常量。

**必须一并处理：** `_assert_staged_o20_no_send_guards_v1`（sql:32）带 `staged` 字样。若 P-REAL 要改名，它是一个**平台侧**函数，改名会同时改变依赖列表与摘要，需与平台侧同步。

### I18 — Q029/Q030 触发器断言：保留

**推荐：三条都保留**——两条正向断言（触发器存在、`tgtype=27`、`tgenabled='A'`、函数体摘要匹配，sql:35–43），一条负向断言（`ct_q029_transition_evidence_exact` 必须不存在，sql:44–45）。

理由：这两组是"禁止发送"的业务护栏。正向断言保证护栏在位，负向断言保证没有另一个同名触发器绕过它。这类断言的价值全在"安装时就不许缺失"，事后检查替代不了。

---

## 2. 权限类决策（I19–I21）

### I19 — `f0_parent_owner_lock_only_v1`：保留

**推荐：保留。**

该策略的形状是 `FOR UPDATE` + `polpermissive = false` + `polroles = ARRAY[owner_id]` + `polqual = 'true'` + `polwithcheck = 'false'`（sql:56–62）。语义是：owner 可以对这些行加锁，但任何写入都被 `WITH CHECK false` 拒绝。

它把"owner 函数只能锁、不能改业务行"写成了一条安装期强制、运行期生效的规则，而不是一条纪律。建议保留，前提是这四张表（`organizations` / `job_runs` / `job_attempts` / `job_leases`）在 P-REAL 中仍以同名同结构存在。

### I20 — 列级 UPDATE 断言：保留

**推荐：保留**（sql:63–70）。同理：`has_column_privilege(owner_id, col, 'UPDATE')` 为真、`has_table_privilege(owner_id, tbl, 'UPDATE')` 为假、且 owner 对这些表其余列无 SELECT 的表要逐列检查。这是"最小授权"的可验证形式。

### I21 — default ACL 断言：保留

**推荐：保留**（sql:71–74）。

它防的是未来：owner 或安装者今后新建对象时，默认 ACL 不得给第三方任何权限。这类问题在安装当天看不出来，只会在半年后某次新建表时泄漏。

---

## 3. 取值类决策（I22–I27）

### I22 — 密码：安装时 `PASSWORD NULL`，凭据另行注入

**推荐：**

```
CREATE ROLE o20_host_relay  ... PASSWORD NULL;
CREATE ROLE o20_job_recovery ... PASSWORD NULL;
```

密码由部署流程在安装后通过 `ALTER ROLE … PASSWORD …` 设置，凭据不进入 SQL 文件、不进入仓库、不进入 `psql` 历史。

**理由：** SQL 文件会被提交、被复制、被备份、被贴进工单。任何写进它的明文密码都应视为已泄露。

**代价：** 存在一个"角色已存在但无法登录"的窗口期。这是 fail-closed，可接受，且应作为部署检查项显式确认。

### I23 — profile 字面量：`DAYU_PRODUCTION_V1`，且 CHECK 用模式而非等值

**推荐取值：`DAYU_PRODUCTION_V1`。**
**推荐约束：`CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$')`。**

理由：`ISOLATED_B1_FIXTURE_ONLY` 的命名方式描述的是"这是什么"，P-REAL 应对称地写成"这是什么"。但**不要**沿用等值 `CHECK` —— 该表 append-only，等值约束会让未来的 P-REAL v2 只能靠新建数据库来落地。用模式约束，将来写入 `DAYU_PRODUCTION_V2` 无需改表；每一行仍然不可变。

### I24 — 错误前缀：`PREAL_*`，并同一次改动内同步客户端

**推荐：改用 `PREAL_*`。**

理由：`B1_*` 指向一个已不存在的身份（synthetic B1）。保留它会让运维在日志里看到 `B1_SCOPE_DENIED` 却查不到任何 B1。

**必须同时处理的耦合：** 客户端若仍按字符串匹配错误码，改名会破坏它。项目规范禁止兼容性 re-export 与双名并存，所以正确做法是**在同一次改动里改掉调用方**，而不是加一层映射。

> **这里有一个越界风险需要 owner 处理：** 调用方很可能是 `dayu/investment/storage/_b1_reserve_pilot.py`，属于受保护文件。我未读取其错误码匹配逻辑，也未做任何修改。若 owner 选择改名，需要明确授权改动该文件的那一处匹配。

### I25 — `workspace_scope` / `database_slot` 的 32 字节取值

**推荐：确定性派生，不引入密钥。**

```
workspace_scope = sha256( "dayu-workspace-scope:v1:" || tenant_uuid_bytes(16) )
database_slot   = sha256( "dayu-database-slot:v1:" || database_name_utf8 || ":" || int8_be(cluster_system_identifier) )
```

**理由：**

- 确定性 → 任何人都能在不持有秘密的前提下重算并核对，符合"可离线复核"的整体取向。
- `database_slot` 混入 `system_identifier` → 把账本行绑到具体集群。把 dump 恢复到另一个集群后，该字段与当前集群重算值不符，可被检出。
- `workspace_scope` 只绑 tenant → 同一租户在集群迁移后保持不变，语义稳定。

**代价：** 两者都不是秘密，不能当认证凭据用。这一点应在规范里写死，避免将来被误用。

### I26 — 三个 UUID 的签发

| 字段 | 推荐来源 |
|---|---|
| `tenant_id` | 业务侧签发，不由安装脚本生成 |
| `installation_id` | 安装时生成一次，v7（或 v4）UUID，落库后不可变 |
| `ledger_id` | `uuidv5(固定命名空间, "dayu-ledger:v1:" || installation_id || ":" || tenant_id)` |

**理由：** `ledger_id` 确定性派生，使"同一 installation + 同一 tenant 只有一个账本"成为可独立重算的性质，而不只是靠 `UNIQUE` 约束。

### I27 — `registered_at`

**推荐：`clock_timestamp()`，并在规范里注明"该值只反映宿主机时钟，不是可信时间戳"。**

若需要可信时间，必须引入外部时间源，不能靠这一列。写清楚比事后争论便宜。

---

## 4. r2 §9-4 / 9-5 / 9-6 的推荐

### §9-4 F 存储的三项

| 项 | 推荐 | 理由 |
|---|---|---|
| 路径根 | 容器内 `/var/lib/dayu/o20-original-f/v1` | 与数据卷分开挂载，便于单独设权限与备份策略 |
| 属主 UID/GID | 镜像构建期固定，不在此手写数值 | 数值必须与运行 O20 的进程一致；写在文档里会与镜像漂移 |
| 权限位 | 目录 `0700`，**发布文件 `0400`**；临时文件写入期 `0600`，发布前改写 | F 是候选中继字节，不应有任何组/其他用户可见性；`o20_f_record_store.py:17` 的正式文件模式即为 `0400` |

### §9-5 `app.tenant_id` 的注入路径

**推荐：**

1. 由 Service/Host 层在**每个事务开头**执行 `SET LOCAL app.tenant_id = '<小写十六进制 UUID>'`。
2. 必须用 `SET LOCAL`，不用 `SET`——连接池归还连接时，事务级设置自动失效；会话级设置会泄漏给下一个使用者。
3. 连接池归还时必须执行 `DISCARD ALL`，作为第二道保险。
4. 值的来源必须是宿主已解析的租户上下文，**不能**取自请求体中原样转发的字段。

第 2、4 两条是这份推荐里唯一不能妥协的部分：前者防跨租户泄漏，后者防伪造。

### §9-6 容器的三项

| 项 | 推荐 |
|---|---|
| 镜像 | 按 digest 钉死（`image@sha256:…`），不用 tag |
| 数据卷宿主路径 | 独立目录，与 F 存储分开；备份策略单独定义（`install_ledger` 一旦写入不可变，恢复后不能靠重装修复） |
| 容器内 UID/GID | 与 §9-4 的属主一致；O20 进程不得以 root 运行 |

---

## 5. 汇总

| # | 推荐 | 一句话理由 |
|---|---|---|
| I16 | 一库多 tenant | 平台侧已是多 tenant；改动仅五处 |
| I17 | 保留函数体摘要钉死 | 删掉即退化为一则注释 |
| I18 | 保留三条触发器断言 | 业务护栏必须在安装期强制 |
| I19 | 保留 lock-only 策略 | 把"只锁不改"写成设施而非纪律 |
| I20 | 保留列级授权断言 | 最小授权的可验证形式 |
| I21 | 保留 default ACL 断言 | 防未来新建对象泄漏 |
| I22 | `PASSWORD NULL` + 另行注入 | 凭据不进文件 |
| I23 | `DAYU_PRODUCTION_V1`，模式约束 | 避免未来版本要重建数据库 |
| I24 | `PREAL_*` + 同步改调用方 | 旧前缀指向不存在的身份 |
| I25 | 确定性 SHA-256 派生 | 可独立重算，不含秘密 |
| I26 | `ledger_id` 用 uuidv5 | 使"一租户一账本"可离线验证 |
| I27 | `clock_timestamp()` | 明确它不可信 |
| 9-4 | `/var/lib/dayu/o20-original-f/v1`、目录 0700 / 发布文件 0400 | F 不应有组可见性 |

> **r1.2 更正（2026-11-24）：** 初版推荐 `/var/lib/dayu/f`，与既有已采纳架构规划冲突。`plan-r2.md:7` 明确固定为 `/var/lib/dayu/o20-original-f/v1`。已改为采该值——原推荐作废，是我未核对既有 GO 的失误。
>
> **r1.3 更正（2026-11-24，Codex 复核 H3）：** 初版写"文件 `0600`"，错误。`o20_f_record_store.py:17` 的 `_FILE_MODE = 0o400`，且 `:136` 严格按此校验；`0600` 只用于写入期的临时文件，发布前会改为 `0400`。按 `0600` 设置正式文件会导致读取被拒。
| 9-5 | `SET LOCAL` + `DISCARD ALL` | 防跨租户泄漏 |
| 9-6 | digest 钉死 + 非 root | 消除镜像漂移 |

---

## 6. 仍未解决、且不在本文件范围的

| # | 项 | 为什么不能在这里解决 |
|---|---|---|
| R1 | `_assert_staged_o20_no_send_guards_v1` 是否随 P-REAL 改名 | 属平台侧函数，改公开影响面 |
| R2 | `_b1_reserve_pilot.py` 的错误码匹配是否改动 | 受保护文件，需 owner 授权 |
| R3 | `FOR SHARE` 对列权限的确切要求 | 需在真实 PG16 实例上实测 |
| R4 | 多 tenant 下 `admission` 链与租户生命周期的关系 | 依赖 Q3 的答法 |

---

## 7. 本文件不做的事

- 不写 SQL
- 不修改 B1 SQL、`_b1_reserve_pilot.py` 或任何受保护文件
- 不把推荐当作 owner 的裁定
- 不声称任何一项已经过真实实例验证
