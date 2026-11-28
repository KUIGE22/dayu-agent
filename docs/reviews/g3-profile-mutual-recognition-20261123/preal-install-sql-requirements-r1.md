# P-REAL 安装 SQL 需求清单（r1）

- 状态：`REQUIREMENTS_ONLY` —— 本文件**不是** SQL，是给 owner 的清单
- 服务对象：`preal-definition-r2.md` §9-1
- 依据：`staged-o20-b1-recovery-registration.sql`（469 行，全文已读）
- 目的：让 owner（或 owner 授权的原安装方）在写 P-REAL 安装脚本时，知道哪些必须改、哪些必须留、哪些还没定

---

## 0. 先说结论

> **r1.1 更正（2026-11-23）：本文件写的"一份新脚本"范围不足。** P-REAL 实际是 **7 个文件、1621 行、内容被 SHA-256 钉死**的资产包：`staged_o20_b1` 是跨文件共享的命名空间（domain、函数、触发器互相引用），且 `utils/install_shadow_o20_recovery_staging.py:11–18` 把这 6 个文件的内容摘要写死在 `_PINS` 里。草案已按此范围产出，见 `preal-install/BUNDLE-r1.md`。以下清单仍然有效，只是适用对象是**整个包**而非单文件。

B1 SQL **不能通过改名复用**。改名只是最小的一层，下面还有两个更大的问题：

1. **它依赖一整套已存在的 `dayu_platform` 对象**，且把六个函数的函数体 SHA256 钉死了。空库里这条装不上。
2. **它的账本结构是"一个数据库 = 一个 tenant"**（`install_ledger` 唯一行）。如果 P-REAL 要多 tenant，表结构本身要改，不是参数问题。

这两条决定 P-REAL 不是"B1 的改名版"，而是一份新脚本。§3 起是逐条清单。

---

## 1. B1 SQL 的结构

| 区块 | 行 | 作用 |
|---|---|---|
| A. 安装前置断言 | :4–78 | 20 余条 `IF ... THEN RAISE 55000`，任一条不满足即 `B1_INSTALL_PREDECESSOR_INVALID` |
| B. 角色与 schema | :80–83 | 建 2 角色 + 1 schema，撤销 PUBLIC 权限 |
| C. 账本与五张表 | :85–175 | `install_ledger` / `admissions` / `admission_ends` / `recovery_scopes` / `recovery_revocations` |
| D. RLS 与不可变触发器 | :177–240 | 每表 `ENABLE`+`FORCE RLS`、`tenant_read` 策略、`deny_change`/`deny_truncate` + `ENABLE ALWAYS` |
| E. 三个函数 | :242–423 | `_read_registration_v1`(INVOKER/STABLE) + `lock_`(DEFINER/VOLATILE) + `snapshot_`(DEFINER/STABLE) |
| F. 属主、授权、隔离自检 | :425–467 | `OWNER TO`、`REVOKE`、`GRANT`、最后的 `B1_INSTALL_ACL_INVALID` 断言 |

---

## 2. 三个非平凡发现

### 2.1 单 tenant 结构（影响最大）

`install_ledger` 的主键是 `PRIMARY KEY (singleton)`，且 `CHECK (singleton IS TRUE)`（:86, :103）。全表**只能有一行**，而该行带一个 `tenant_id`（:89）。

因此 B1 的语义是：**一个数据库 = 一个 tenant**。

P-REAL 必须回答：多 tenant 怎么办？

- [ ] 一 tenant 一库（保持表结构）
- [ ] 一库多 tenant（`install_ledger` 改为按 tenant 多行：删 `singleton` 列、主键改 `(tenant_id)`、**删除 `UNIQUE (installation_id)`**、替换两处 `l.singleton` 引用、迁移 `GRANT UPDATE` 列）

**这不是配置项，但也不是重写。** 实际改动为 6 处，逐条列于 `preal-install-sql-decisions-r1.md` §0 与 `preal-install/BUNDLE-r1.md` §3.2。其余表结构本来就按 tenant 切分。

> **r1.1 更正（2026-11-24）：** 初版称"选第二项等于重写第 C 区块"，属夸大。同轮另有 5 处 vs 6 处的计数错误，均以 `BUNDLE-r1.md` §3.2 为准。

### 2.2 对 `dayu_platform` 的硬依赖

安装前置断言要求以下对象**存在且函数体 SHA256 逐字匹配**：

| 对象 | 行 | 约束 |
|---|---|---|
| `issue_bound_agent_send_authority_v1`（15 参数） | :23–29 | owner 为 `dayu_platform_function_owner`、`prosecdef`、`'v'`、`'u'`、非 strict、`proconfig` 精确等于两元素数组、`prosrc` 摘要 = `89b60314…4418`、EXECUTE 仅授予 `dayu_platform_app`、无 grant option |
| `reconcile_agent_run_correlation_v2` | :30–34 | 函数体摘要 `8f724ea8…c5cf` |
| `_assert_staged_o20_no_send_guards_v1` | :30–34 | 函数体摘要 `0a61c0f3…d51e` |
| `canonical_frame_v1` / `bound_agent_send_authority_request_encoder_v1` / `provider_send_authority_encoder_v1` | :46–55 | 三者均为 INVOKER + `'i'` + `'s'` + strict + 除 owner 外无 EXECUTE |
| 两张表的 `tr_q029/tg…` 触发器 | :35–43 | `tgtype=27`、`tgenabled='A'`、函数体摘要钉死 |
| `ct_q029_transition_evidence_exact` 触发器 | :44–45 | **必须不存在** |

注意 :26 那串摘要是对**函数源码**做的，不是对编译产物。任何一行注释改动都会让安装失败。

**P-REAL 需要 owner 决定：**

- [ ] 保持这套依赖（则部署顺序必须先建完整 `dayu_platform` schema，且这些函数体一字不改）
- [ ] 保留语义、放弃摘要钉死（等价于放宽一个安全断言，需 owner 明示接受）
- [ ] 重新出具 P-REAL 专属的依赖清单与摘要

### 2.3 密码嵌入问题

D7 选了 scram-sha-256，但 B1 用 `PASSWORD NULL`（:80–81）。直接改成 `PASSWORD '...'` 会把明文凭据写进 SQL 文件与 `psql` 历史。

三种处理方式：

- [ ] 建角色仍用 `PASSWORD NULL`，部署流程另行 `ALTER ROLE ... PASSWORD`（凭据由部署者输入，不入库不入文件）
- [ ] `\set` 变量注入（仍有 `psql` 历史风险）
- [ ] 改 cert 认证（推翻 D7）

推荐第一种：把密码从安装脚本里彻底移出。

---

## 3. 必须改的清单（名称落实）

### I1 — schema 名

`staged_o20_b1` → `o20_f_runtime`。出现位置：

| 行 | 用途 |
|---|---|
| :16 | 前置断言（不存在） |
| :82, :83 | `CREATE SCHEMA` / `REVOKE` |
| :85, :110, :139, :149, :164 | `CREATE TABLE` 限定名 |
| :135, :136, :146, :161, :174 | `REFERENCES` 限定名 |
| :177–423 | 全部函数名限定名 |
| :184–240 | 全部 `ALTER TABLE` / `POLICY` / `TRIGGER` |
| :425–439 | 全部 `ALTER FUNCTION` / `REVOKE` / `GRANT` |
| :461 | 隔离自检的排除列表 `NOT IN (…,'staged_o20_b1')` |

### I2 — relay 角色名

`staged_o20_host_relay` → `o20_host_relay`。出现位置：

| 行 | 用途 | 注意 |
|---|---|---|
| :17 | 前置断言 | |
| :80 | `CREATE ROLE` | |
| :96 | **`CHECK (relay_name = 'staged_o20_host_relay')`** | 账本表结构本身钉死了名字 |
| :430–434 | `REVOKE` 列表 | |
| :443 | 隔离自检 | |

### I3 — reader 角色名

`staged_o20_job_recovery` → `o20_job_recovery`。出现位置：

| 行 | 用途 | 注意 |
|---|---|---|
| :17 | 前置断言 | |
| :81 | `CREATE ROLE` | |
| :98 | **`CHECK (reader_name = 'staged_o20_job_recovery')`** | 同上 |
| :256 | `_read_registration_v1` 内的字面量 `r.rolname='staged_o20_job_recovery'` | 函数体 |
| :287, :289 | `lock_` 运行时身份检查 | 函数体 |
| :375, :377 | `snapshot_` 运行时身份检查 | 函数体 |
| :430–434 | `REVOKE` 列表 | |
| :439 | `GRANT EXECUTE` | |
| :443 | 隔离自检 | |

### I4 — profile 字面量

:101 `CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')`。

需要 `preal-definition-r2.md` §9-2 的取值。**注意：该表有 `deny_change` 触发器且 `ENABLE ALWAYS`（:188–193），写入后永久不可改。** 取错值只能重建数据库。

### I5 — 错误消息前缀

`B1_*`（:75, :180, :285, :292, :296, :299, :303, :309, :311, :324, :341, :347, :353, :373, :380, :384, :387, :391, :394, :415, :421, :464）建议改为 `PREAL_*` 或保持。属命名一致性问题，需 owner 定。

---

## 4. 必须原样保留的清单

这些都是 D1/D4 已确认的安全属性，改名时不得削弱。

### I6 — 安装前置的会话断言（:9–13）

7 条：`current_user = session_user`、`role = 'none'`、`server_version_num = '160014'`、`pg_my_temp_schema() = 0`、`transaction_isolation = read committed`、`transaction_read_only = off`、`session_replication_role = 'origin'`，外加 installer 必须 `rolsuper`。

### I7 — 实例断言（:14–15）

`pg_control_system()` 返回非空行（要求 superuser 或 `pg_monitor`）、`pg_database` 中当前库存在且 OID ≠ 0。

### I8 — 角色形态断言（:18–22）

- owner 角色：非 login/super/createrole/createdb/inherit/replication/bypassrls
- owner 在 `pg_auth_members` 零行（同时检查 `member` 与 `roleid` 两侧）
- `dayu_platform_app` / `_audit` / `_system_executor` 三者均存在且**不是** owner 成员

### I9 — 运行时身份断言

`lock_` :287–293、`snapshot_` :375–381。含：`current_user`、`session_user`、`role`、`pg_my_temp_schema()`、`session_replication_role`，以及从 `pg_roles` + `pg_auth_members` 复核角色形态与零成员关系。

### I10 — tenant GUC 绑定

:295–300 / :383–388：`nullif(current_setting('app.tenant_id',true),'')::uuid` 必须逐字等于 `p_tenant`，转换失败也返回 `B1_SCOPE_DENIED`。

### I11 — 事务模式

`lock_`：`read committed` + `read_only = off`（:301–304）
`snapshot_`：`repeatable read` + `read_only = on`（:389–392）

### I12 — 表级不可变

每表 `ENABLE` + `FORCE ROW LEVEL SECURITY`、`tenant_read` 策略、`deny_change`/`deny_truncate` 触发器 + `ENABLE ALWAYS`（:184–237）。

### I13 — 函数属性

三个函数 `OWNER TO dayu_platform_function_owner`（:425–429）；两个 DEFINER 函数带 `SET search_path=pg_catalog,dayu_platform SET row_security=on`（:271, :361）；`reject_change_v1` 为 SECURITY INVOKER（:178）。

### I14 — 授权形态

reader 对 schema 仅 USAGE、对表零权限、仅对两个函数 EXECUTE（:435–439）；`GRANT UPDATE (singleton)` 只授列不授表（:437）。

### I15 — 隔离自检（:441–467）

安装末尾必须断言两个 O20 角色可连接当前库（`CONNECT`），且无当前库或任何 schema 的 `CREATE`、无角色成员关系、无 `dayu_*` schema 的 `USAGE`、无其下表或列的权限及序列权限。对可访问的非系统 schema，角色也不得执行 O20 runtime schema 以外的非触发器 volatile 函数。原文把 `CONNECT` 条件写反了。SQL 用 `NOT has_database_privilege(..., 'CONNECT')` 触发拒绝。

---

## 5. 待 owner 决定的清单

| # | 项 | 依据 | 影响 |
|---|---|---|---|
| I16 | 单 tenant 还是多 tenant（§2.1） | :86, :103, :107, :256, :306, :437 | 决定 6 处改动是否应用；非重写 |
| I17 | 是否保留 `dayu_platform` 六函数摘要钉死（§2.2） | :23–55 | 决定部署前置条件与安全强度 |
| I18 | 是否保留 Q029/Q030 触发器断言与"该触发器必须不存在"（:35–45） | | |
| I19 | 是否保留 `f0_parent_owner_lock_only_v1` 策略断言（:56–62，四张核心业务表） | | 依赖 `dayu_platform` 表结构 |
| I20 | 是否保留列级 UPDATE 授权断言（:63–70，四张表） | | 同上 |
| I21 | 是否保留 default ACL 断言（:71–74） | | |
| I22 | 密码处理方式（§2.3） | :80–81 | |
| I23 | profile 字面量取值 | :101 | 写错不可改 |
| I24 | 错误消息前缀（I5） | | |
| I25 | `workspace_scope` / `database_slot` 的 32B 取值与生成规则 | :99–100 | r2 §9-3 |
| I26 | `installation_id` / `ledger_id` / `tenant_id` 的签发方式 | :87–89 | 三个都必须非全零 UUID |
| I27 | `registered_at` 时间源 | :102 | 要求 `isfinite` |

---

## 6. 建议的验收方式

写完后，至少要有四类验证：

| 验证 | 内容 |
|---|---|
| V1 正向 | 在满足前置的干净实例上安装成功，且末尾隔离自检通过 |
| V2 前置拒绝 | 对 §4 的每条断言构造一个违反场景，确认各自返回对应错误码（`55000` / `B1_INSTALL_PREDECESSOR_INVALID` / `B1_INSTALL_ACL_INVALID`） |
| V3 重复安装 | 第二次执行必须失败（schema 已存在） |
| V4 不可变 | 安装后尝试 `UPDATE`/`DELETE`/`TRUNCATE` 五张表，全部被拒 |

其中 V2 的每条场景必须真的被执行过，不能是"代码看起来会拒绝"。这一条与 `utils.validate_handoff_docs` 的口径一致：任何"模拟/未实际执行"的结论都不算通过。

---

## 7. 本文件不做的事

- 不写 SQL
- 不修改 B1 SQL 或 `_b1_reserve_pilot.py`
- 不替 owner 判定 I16–I27
- 不声称 P-REAL 安装脚本可以"由实施者改出来"（`plan-r2.md:25`）
