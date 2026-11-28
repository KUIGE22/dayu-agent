# P-REAL 首次定义（草案 r1）

> **SUPERSEDED_BY：`preal-definition-r2.md`（2026-11-23）。** 保留以留痕，不再作为有效规范。

- 状态：`SUPERSEDED`
- 承接：`owner-ruling-draft-r2.md` §8（owner 于 2026-11-23 确认：无真实部署）
- 定位：G3 从"真实部署 profile 与 synthetic B1 互认"改写为"**正式部署 profile 的首次定义**"
- 本文件是规范草案，不是实施计划。owner 接受后进入部署，部署后的采集才有意义。

---

## 1. 为什么不是"互认"

互认需要两侧都存在。现在只有 synthetic 一侧：

- `ISOLATED_B1_FIXTURE_ONLY` 存在，且是唯一被接受过的 profile
- 正式部署一侧**不存在**

因此比对表失去右侧。G3 的正确形态变成：先定义 P-REAL，再部署，再对着自己的定义验收。

这带来一个真实的好处和一个真实的风险：

| | 内容 |
|---|---|
| **好处** | 没有存量部署要迁就。所有参数都可以按正确的方式选，而不是按既成事实将就 |
| **风险** | P-REAL 在被实际部署并验收之前，始终是**纸面合同**。纸面合同不是证据 |

所以 P-REAL 的关闭条件不是"文档写完"，而是"部署完成 + 首次采集与规范逐条相符"。

---

## 2. 决策点

以下每项都需要 owner 决定。我给推荐值和理由，但决定权在 owner。

### D1 — PostgreSQL 版本（最关键的单项）

| 选项 | 代价 | 收益 |
|---|---|---|
| **16.14（推荐）** | 精确钉死在 minor，每次小版本升级都要处理；PG16 支持到 2028-11 | 唯一被接受的合同（B1 SQL + `_PILOT_PG_VERSION`）**继续有效**，零重新验证 |
| 17.x | 需重新验证 B1 SQL 中全部目录依赖构造（`aclexplode` / `acldefault` / `pg_auth_members` 列集 / `pg_policy.polpermissive` / `tgtype` 位编码 / `pg_control_system()` 权限 / `SET row_security` 在 SECURITY DEFINER 下的求值） | 与同机另一应用一致；支持期更长 |

**推荐 16.14。** 理由：现在没有存量部署，选择权完全在手上。这种情况下应当选**让已接受合同继续有效**的那一侧，而不是先选版本、再回头返工约 470 行 SQL 的目录语义。返工成本是确定的，收益是"版本更新一点"，不划算。

如果选择 17.x，本文 §4 的全部规范条目都需要重新验证后才能沿用，不能照抄。

- [x] **D1 = 16.14 —— owner 已确认（2026-11-23）**
- [ ] ~~D1 = 17.x~~

> **已确认决定。** 本项不再待定，§4 中所有依赖版本的条目据此定稿。
> **已知并接受的代价：** PG16 支持期至 2028-11；`160014` 为精确 minor 钉死，每次小版本安全更新都需同步修改 `sql:11` 与 `_b1_reserve_pilot.py:18` 并重新验证。
> **后续动作：** 若未来升级到 17.x，需重新验证 B1 SQL 中全部目录依赖构造（`aclexplode` / `acldefault` / `pg_auth_members` 列集 / `pg_policy.polpermissive` / `tgtype` 位编码 / `pg_control_system()` 权限 / `SET row_security` 在 SECURITY DEFINER 下的求值），并修订 P18。

### D2 — 角色体系

沿用 B1 的六角色模型：

| 角色 | 属性 | 职责 |
|---|---|---|
| `dayu_platform_function_owner` | NOLOGIN，七属性全否，零成员关系 | 全部 `SECURITY DEFINER` 函数的所有者 |
| `dayu_platform_app` | LOGIN | 业务写入 |
| `dayu_platform_audit` | LOGIN | 审计读取 |
| `dayu_platform_system_executor` | LOGIN | 系统执行 |
| `<p>_host_relay` | LOGIN NOINHERIT | relay 投递 |
| `<p>_job_recovery` | LOGIN NOINHERIT，零成员关系 | Recovery reader |

命名前缀建议用 `preal_` 或 `prod_` 取代 `staged_o20_`。理由：`staged` 与 `b1` 在正式环境里是误导性命名，且与 synthetic 的角色名共存会让人误判。

- [x] **接受：平台级角色保留 `dayu_platform_*` 原名不动；两个 O20 角色去掉 `staged_` 前缀 → `o20_host_relay` / `o20_job_recovery` —— owner 已确认（2026-11-23）**
- [ ] ~~修改~~

> 推荐理由：`dayu_platform_app` / `_audit` / `_system_executor` / `_function_owner` 本就是平台级正式命名，无需改动；只有 `staged_o20_*` 里的 `staged` 是误导词，摘掉即可，其余语义不动。

### D3 — Schema 命名

B1 用 `staged_o20_b1`。正式环境建议 `o20_f_runtime`。

注意：**不能**沿用 `staged_o20_b1`。原因不仅是命名误导——如果将来需要在同一实例验证 synthetic，同名 schema 会直接冲突（B1 安装前置断言该 schema 不存在）。

- [x] **D3 = `o20_f_runtime` —— owner 已确认（2026-11-23）**
- [ ] ~~其他~~

### D4 — 隔离不变量

§3.1 的八条会话不变量**全部保留**，作为 P-REAL 的强制规范（见 §4 的 P1–P8）。这些与实例无关，没有放宽的理由。

- [x] **全部保留，无例外 —— owner 已确认（2026-11-23）**
- [ ] ~~有例外~~

> 推荐理由：P1–P8 是零成本的断言，删任何一条都在削弱 synthetic 唯一验证过的东西。

### D5 — F 存储

需要明确：路径、文件系统、属主 UID/GID、权限位、是否加密、`StableReadFactsV1` 九元组的采集时机。

- [x] **现在只定路径根、属主 UID/GID、权限位；来源证明与九元组采集时机等 G1 关闭时一并确定 —— owner 已确认（2026-11-23）**
- [ ] ~~现在全部确定~~
- [ ] ~~全部待定~~

### D6 — 部署形态

容器 / 主机 / 托管服务。影响身份采集方式（`ps` 可见性、socket 认证、`pg_control_system()` 权限）。

- [x] **容器，独立 PG 实例 —— owner 已确认（2026-11-23）**
- [ ] ~~主机~~
- [ ] ~~其他~~

> 推荐理由：与现有运维一致。**关键约束：不得复用 `investment-agent-platform` 那个库**——它是另一个应用的数据库（47 张表、单 `public` schema、超级用户 `investment`），与 Dayu 无任何交集。必须另起专用实例。

### D7 — 认证方式

B1 的 synthetic 用 `PASSWORD NULL` + 本地 socket。正式部署需要定义：peer / scram / 证书，以及凭据存放位置。

- [ ] ~~peer（仅本机）~~
- [x] **scram-sha-256，仅容器内网，DB 端口不映射到宿主 —— owner 已确认（2026-11-23）**
- [ ] ~~证书~~
- [ ] ~~待定~~

> 推荐理由：peer 认证跨容器需共享 socket 卷，多一个活动部件却没换来实际隔离收益——网络已隔离。
> **兼容性说明：** B1 建角色使用 `PASSWORD NULL`，但 P9–P12 的断言只检查 `rolcanlogin` 与七个权限属性，**不检查密码是否存在**，因此改用 scram 不违反任何一条规范。

---

## 3. P-REAL 的分层

P-REAL **不能**整体定义，因为它的三部分依赖状态不同：

| 层 | 内容 | 状态 |
|---|---|---|
| **P-REAL-core** | 版本、角色、schema、会话不变量、隔离、认证 | **可立即定义**（本文 §4） |
| **P-REAL-delivery** | relay 如何实际交付 F 及来源证据 | **BLOCKED on G1** |
| **P-REAL-history** | 历史 origin / 祖先 closure 的离线可复核导出 | **BLOCKED on G2** |

**这一点必须写清楚：G3 改写不等于 S2 解除阻塞。** S2 仍受 G1/G2 约束（`plan-r2.md:151–154`）。P-REAL-core 可以先定，但完整正式运行入口仍需要 G1/G2 的合同被 owner 接受。

---

## 4. P-REAL-core 规范条目

以下每一条都是可验收的断言。部署后逐条采集证据。

### 4.1 会话不变量

| # | 断言 | 依据 |
|---|---|---|
| P1 | snapshot 调用时 `session_user = <前缀>_job_recovery` | sql:375 |
| P2 | snapshot 调用时 `current_user = dayu_platform_function_owner` | sql:375 |
| P3 | `current_setting('role') = 'none'` | sql:376 |
| P4 | `pg_my_temp_schema() = 0` | sql:376 |
| P5 | `current_setting('session_replication_role') = 'origin'` | sql:376 |
| P6 | `current_setting('app.tenant_id')` 逐字等于请求的 tenant | sql:383 |
| P7 | snapshot 事务 `repeatable read` + `read_only = on` | sql:389 |
| P8 | lock 事务 `read committed` + `read_only = off` | sql:301 |

### 4.2 角色形态

| # | 断言 | 依据 |
|---|---|---|
| P9 | reader 角色 `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls | sql:289–291 |
| P10 | reader 角色在 `pg_auth_members` 中零行 | sql:291 |
| P11 | owner 角色 NOLOGIN，七属性全否，`pg_auth_members` 中零行 | sql:18–20 |
| P12 | `dayu_platform_app` / `_audit` / `_system_executor` 均存在，且都不是 owner 的成员 | sql:21–22 |

### 4.3 结构不变量

| # | 断言 | 依据 |
|---|---|---|
| P13 | 全部 O20 表 `ENABLE` + `FORCE ROW LEVEL SECURITY` | sql:184–187 |
| P14 | 全部 O20 表带 `BEFORE UPDATE OR DELETE` 与 `BEFORE TRUNCATE` 拒绝触发器，且 `ENABLE ALWAYS` | sql:188–193 |
| P15 | 全部 `SECURITY DEFINER` 函数 `proowner = dayu_platform_function_owner`，`proconfig` 含 `search_path` 与 `row_security=on` | sql:270–271 |
| P16 | reader 对 O20 schema 仅有 `USAGE`，对表零权限，仅对两个函数有 `EXECUTE` | sql:435–439 |
| P17 | 安装后 `staged_o20_*` / `preal_*` 角色对 `dayu_*` schema 与对象零权限（sql:441–467 的隔离断言） | sql:441–467 |

### 4.4 版本与实例

| # | 断言 | 依据 |
|---|---|---|
| P18 | `server_version_num` = **`160014`**（D1 已确认，不再是待选值） | sql:11 |
| P19 | `pg_control_system().system_identifier` 记录入 `install_ledger` | sql:90 |
| P20 | `database_oid` / `database_name` 记录入 `install_ledger`，且运行时交叉校验 | sql:91–92, 250 |

---

## 5. P-REAL 与 synthetic 的关系：蕴含，不是并列

`owner-ruling-draft-r2.md` §2 曾推出"profile 并列"。那是在假设两侧都存在的前提下。现在只有一侧存在，关系应改写为：

**P-REAL ⊇ ISOLATED_B1_FIXTURE_ONLY 的全部隔离属性。**

- P-REAL **必须**满足 P1–P17（这些是安全属性，与实例无关）
- P-REAL **不应**继承 synthetic 的：profile 字面量、实例身份、`server_version_num` 的测试取值（若 D1 选 17.x）、角色名前缀、schema 名

这个改写有一个实际好处：synthetic 的价值被保住了——它验证过的隔离属性直接成为正式环境的规范，不需要重新论证。失去的只是"实例身份相同"这个本来就不该追求的目标。

---

## 6. 验收路径

1. ~~本文定稿，owner 接受（逐项勾选 §2 的 D1–D7）~~ —— **已完成，2026-11-23**
2. 按 P-REAL-core 实际部署**第一次正式实例**
3. 用 `owner-ruling-draft-r2.md` §5.1 的 anchor 格式采集 F1–F10（此时 `target` 字段终于有真实指向）
4. 逐条比对 P18–P20 与 P9–P17
5. 有偏差 → owner 裁定是修部署还是修规范。**不允许**由实施者自行选择让偏差"通过"
6. P-REAL-core 标记 `ACCEPTED`；P-REAL-delivery / history 仍等 G1/G2

第 5 步是这份文档里唯一不可省略的纪律。偏差的处理方式如果交给实施者，前面所有条款都会退化成自证。

---

## 7. 开放问题

| # | 问题 | 影响 |
|---|---|---|
| Q1 | G1 / G2 何时能由 owner 起草并接受 | 决定 P-REAL-delivery / history 能否开始 |
| Q2 | 备份与恢复策略（`install_ledger` 一旦写入不可变） | 影响部署前的规划 |
| Q3 | tenant 生命周期（创建/销毁）与 `app.tenant_id` 的注入路径 | 影响 P6 的可实现性 |
| Q4 | F 文件的来源证明（谁写、谁读、如何留下可复核痕迹） | 与 G1 重叠 |
| Q5 | 首个 tenant 从哪来（全新空库 vs 从开发副本迁移） | 影响是否需要一次性迁移脚本 |

---

## 8. 本文件明确不做的事

- ~~不选定版本（D1 留给 owner）~~ —— **D1–D7 已由 owner 确认（2026-11-23）**
- 不部署任何东西
- 不修改 B1 SQL 或 `_b1_reserve_pilot.py`
- 不声称 P-REAL 已成立——它要通过"部署 + 采集 + 比对"才算成立
- 不解除 S2 的阻塞（G1/G2 仍未决）
