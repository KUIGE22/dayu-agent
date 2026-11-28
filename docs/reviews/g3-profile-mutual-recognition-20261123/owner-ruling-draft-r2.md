# G3 Profile 互认裁定（草案 r2）

- 状态：`DRAFT_PENDING_OWNER_ATTESTATION`
- 版本：r2（2026-11-23），撤销 r1 的 §3.4 版本测量
- 裁定主体：原安装 / B1 权限与 F 部署 owner（下称 "owner"）
- 受影响门：G3（`plan-r2.md:25`）
- 本文件不构成裁定。owner 逐段确认并签署后，本文升级为 `owner-ruling-r1.md`，G3 方可标记关闭。
- 本文件由助手起草。助手的文本在任何情况下不构成 owner 的证言，也不为任何字段的真实性背书。

---

## 0. 修订记录

### r2（2026-11-23）— 撤销一次错误的证据采集

r1 曾记录 `server_version_num = 170010` 并据此勾选分支 3.4-B。**该记录已撤销**，原因：

采集对象 `investment-agent-platform-postgres-1` 经复核**不是 Dayu 的真实部署库**。复核依据：

| 探测项 | 结果 |
|---|---|
| `pg_namespace` 中非系统 schema | 仅 `public`，无 `dayu_platform` |
| `to_regclass('dayu_platform.job_runs')` | NULL |
| `to_regclass('dayu_platform.agent_research_invocations')` | NULL |
| `to_regclass('public.organizations')` | NULL |
| `public` 下 47 张表 | `companies`/`claims`/`documents`/`positions`/`trade_executions`/`research_runs` 等，与 Dayu 领域模型不重合 |
| 非系统角色 | 仅 `investment`（超级用户） |
| Dayu 相关容器 | 仅 `dayu-slice11-config-readiness-probe-1794647332816`，`Exited (1)` 8 天前，无 compose 标签 |
| Dayu 相关 docker volume | 无 |

**结论：`170010` 描述的是另一个应用，不能作为 H1 的证据。H1 回到 `OPEN`。**

保留本节而非删除，是为了留下"此路已排除"的记录，避免后续再次误采同一容器。

---

## 1. 受审对象

| 项 | 路径 / 事实 | 只读依据 |
|---|---|---|
| B1 权威 SQL | `docs/plans/shadow-execution-owner-20261114/staged-o20-b1-recovery-registration.sql` | 全文已读 |
| B1 运行时身份契约 | `dayu/investment/storage/_b1_reserve_pilot.py:33–92` | 全文已读 |
| 门定义 | `plan-r2.md:25`（G1/G2/G3） | 已读 |
| 阻断规则 | `plan-r2.md:162`（"没有材料时正确结果是 BLOCKED"） | 已读 |

---

## 2. 结构性结论（先决，不属于逐字段比对）

以下三条使 "让真实环境长得像 synthetic 从而互认" 在工程上不可达：

1. **SQL 只能安装一次。** 安装前置断言 `to_regnamespace('staged_o20_b1') IS NULL`（sql:16），已存在即 `B1_INSTALL_PREDECESSOR_INVALID`。
2. **两个 staged 角色必须不存在。** `staged_o20_host_relay` / `staged_o20_job_recovery` 任一已存在即拒绝安装（sql:17）。
3. **profile 字面量唯一。** `install_ledger.profile` 带 `CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')`（sql:101）。该表只有 `INSERT` 无 `UPDATE`（sql:188–193 deny_change 触发器），因此一行入库后其 profile 值**永久不可变**。

**推论**：真实部署不可能被这份 SQL 描述，也不可能与它共用 schema。G3 的唯一可行形态是 **profile 并列 + 字段级裁定**，而非 profile 统一。

owner 需在此确认或推翻此推论：

- [ ] 确认推论成立 → 进入第 3 节逐字段裁定
- [ ] 推翻（请写明推翻依据）→ 本文作废，重新起草

---

## 3. 字段裁决表

裁决类别：
- **`MUST_EQUAL`** — 真实值与 synthetic 契约必须逐字相等；不等即 G3 不解。
- **`MUST_DIFFER`** — 真实值**必须**与 synthetic 不同；若相等，说明所谓"真实环境"实为该测试实例，本裁定无效。
- **`SCOPED_DIFFER`** — 允许不同，但每处不同须在 §5 证据中单独记录并由 owner 判定可接受。
- **`REDEFINE`** — synthetic 的取值在真实 profile 下无意义，真实 profile 必须另立取值与合同。

### 3.1 会话不变量（与实例无关，必须一致）

| 字段 | synthetic 契约值 | 裁决 | 真实值（待采） |
|---|---|---|---|
| `session_user`（snapshot 调用时） | `staged_o20_job_recovery` | MUST_EQUAL | |
| `current_user`（snapshot 调用时） | `dayu_platform_function_owner` | MUST_EQUAL | |
| `current_setting('role')` | `none` | MUST_EQUAL | |
| `pg_my_temp_schema()` | `0` | MUST_EQUAL | |
| `current_setting('session_replication_role')` | `origin` | MUST_EQUAL | |
| `current_setting('app.tenant_id')` | 逐字等于 `p_tenant` | MUST_EQUAL | |
| snapshot 事务模式 | `repeatable read` + `read_only = on`（sql:389–392） | MUST_EQUAL | |
| lock 事务模式 | `read committed` + `read_only = off`（sql:301–304） | MUST_EQUAL | |

### 3.2 角色形态

| 字段 | synthetic 契约值 | 裁决 | 真实值（待采） |
|---|---|---|---|
| reader 角色属性 | `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls（sql:80–81, 289–291） | MUST_EQUAL | |
| reader 角色成员关系 | **零**行 `pg_auth_members`（sql:291） | MUST_EQUAL | |
| owner 角色属性 | NOLOGIN + 七个属性全否（sql:18–19） | MUST_EQUAL | |
| owner 角色成员关系 | **零**行（sql:20） | MUST_EQUAL | ⚠ 高风险，见 §4.1 |
| app/audit/system_executor 三者存在 | 均存在（sql:21） | MUST_EQUAL | |
| app/audit/system_executor 是否为 owner 成员 | 均否（sql:21–22） | MUST_EQUAL | ⚠ 高风险，见 §4.1 |

### 3.3 实例身份（必须不同）

| 字段 | synthetic 取值 | 裁决 | 真实值（待采） |
|---|---|---|---|
| `system_identifier`（`pg_control_system()`） | 测试集群值 | MUST_DIFFER | |
| `database_oid` | 测试库 OID | MUST_DIFFER | |
| `database_name` | 测试库名 | MUST_DIFFER | |
| `postmaster_start_at` | 测试实例启动时刻 | MUST_DIFFER | |
| `schema_oid` / `correlation_table_oid` / 4×`function_oid` / `policy_oid` | 测试集群分配 | MUST_DIFFER | |
| Host 进程 OS UID / GID | 测试运行身份 | MUST_DIFFER | |

> 这一组的判据方向与 3.1/3.2 相反。**相同才是失败信号。**

### 3.4 版本（硬门槛）

| 字段 | synthetic 契约值 | 裁决 | 真实值 |
|---|---|---|---|
| `server_version_num` | `160014`（sql:11；`_b1_reserve_pilot.py:18,71`） | **MUST_EQUAL** | **未测定（H1 = OPEN）** |

**分支判定：**

- [ ] **分支 3.4-A：真实值 = `160014`** → 版本门槛通过，继续 §3.5 及 §5 采集。
- [ ] **分支 3.4-B：真实值 ≠ `160014`** → 版本门槛否决。§3.5、§5 标注 `SUPERSEDED`（不删除）；G3 转入"真实 profile 需独立运行期合同"分支。
- [x] **分支未定** —— 尚无指向 Dayu 真实部署的有效测量。见 §0。

**前置条件（不满足则分支无法判定）：**

必须先回答 §8 的问题：Dayu 的真实部署库在哪。在这一点澄清之前，任何版本测量都是无效采集。

### 3.5 Profile 标识

> **状态：有效，待 §3.4 分支确定后展开。** 若最终判定为 3.4-B，按 §3.4 的说明标注 `SUPERSEDED`，不删除。

| 字段 | synthetic 契约值 | 裁决 | 真实 profile 取值 |
|---|---|---|---|
| `install_ledger.profile` | `ISOLATED_B1_FIXTURE_ONLY` | **REDEFINE** | 需 owner 命名（建议 `P-REAL-<语义版本>`） |
| `workspace_scope`（32B） | 测试值 | REDEFINE | 需定义生成规则 |
| `database_slot`（32B） | 测试值 | REDEFINE | 需定义生成规则 |
| `resource_scope` / `scope_generation`（UUID） | 测试值 | REDEFINE | 需定义签发主体 |
| `directory_sha256` | 测试目录摘要 | REDEFINE | 需定义计算范围（含/不含哪些文件） |

---

## 4. 硬门槛与已知冲突

### 4.1 最可能卡住的一条：owner 角色零成员关系

synthetic 的安装前置断言 `dayu_platform_function_owner` 在 `pg_auth_members` 中**零行**，且 `dayu_platform_app` / `_audit` / `_system_executor` 都不是它的成员（sql:20–22）。

真实部署的 `dayu_platform_function_owner` 是 `SECURITY DEFINER` 函数的所有者。若真实环境存在任何指向它的角色授予（即便只是历史遗留、即便当前未被使用），synthetic 的准入就会把真实环境判为"不合格"。而这**不是真实环境的缺陷**——隔离合成环境刻意构造的属性，不能反过来当作生产环境的准入标准。

owner 需裁定：

- [ ] 真实 `pg_auth_members` 中确实零行 → 无需额外裁定
- [ ] 存在成员关系 → 裁定其是否可接受；若不可接受，必须由 owner 决定是撤销授权（**涉及真实环境变更，超出本文件范围**）还是修订 P-REAL 合同

### 4.2 硬门槛汇总

| # | 门槛 | 状态 | 归属 |
|---|---|---|---|
| H0 | 能指向一个确认为 Dayu 真实部署的数据库 | **OPEN** —— 当前无有效指向，见 §8 | owner |
| H1 | `server_version_num = 160014` | **OPEN** —— 未测定（r1 的测量已撤销） | owner |
| H2 | reader 角色零成员关系 | 未测 | owner |
| H3 | owner 角色零成员关系 | 未测，见 §4.1 | owner |
| H4 | 实例身份与 synthetic 全部不同 | 未测 | owner |
| H5 | 真实 profile 与 `ISOLATED_B1_FIXTURE_ONLY` 并列且隔离 | 未裁定 | owner |

**这六条只能由 owner 本人判定。实施者、任何 LLM、任何"qualified"类占位符均不得代填（`plan-r2.md:25`、`:162`）。**

---

## 5. 证据清单

### 5.1 anchor 定义（唯一仍然有效的部分）

每条真实值对应一条采集记录。记录须包含下列锚点，用于证明采集发生在同一实例的同一生命周期内：

```json
{
  "collected_at": "<ISO-8601 带时区>",
  "collected_by": "<owner 身份标识>",
  "target": "<主机 / 容器 / 部署标识，必须能与 §8 的确认结论对上>",
  "anchor": {
    "system_identifier": "<pg_control_system()>",
    "postmaster_start_at": "<pg_postmaster_start_time()>",
    "server_version_num": "<current_setting>"
  },
  "facts": { }
}
```

新增 `target` 字段（r2）：没有它，无法防止 r1 那类"认错库"的采集被当作有效证据。`target` 必须能追溯到 §8 的确认结论。

`anchor` 的作用：`system_identifier` 与 `postmaster_start_at` 在采集期间不得变化。若两次采集的 anchor 不一致，说明中途换了实例或重启过，两次记录不得合并为一份证据。

### 5.2 待采集事实

| # | 事实 | 来源 |
|---|---|---|
| F1 | `version()`, `server_version_num`, `system_identifier` | `pg_control_system()` |
| F2 | `oid`, `datname`, `datdba` of `current_database()` | `pg_database` |
| F3 | `pg_postmaster_start_time()` | |
| F4 | `current_user`, `session_user`, `role`, `pg_my_temp_schema()`, `session_replication_role` | |
| F5 | 全部 `dayu_platform%` / `staged_o20%` 角色及其七个属性 | `pg_roles` |
| F6 | 全部 `pg_auth_members` 行（member / roleid / grantor / admin_option） | |
| F7 | `pg_namespace` 中 `staged_o20%` 是否已存在 | |
| F8 | Host 进程 OS `uid`/`gid`/`pid`/`comm` | `ps` |
| F9 | F 文件的稳定读取事实九元组 `dev/ino/uid/gid/mode/nlink/size/mtime_ns/ctime_ns` | `stat` |
| F10 | F 文件路径、所在文件系统、属主 | |

---

## 6. 签署要素

owner 签署本文时须明确：

1. §2 结构性推论确认或推翻
2. §8 真实部署指向（H0）
3. §3.4 版本分支勾选（3.4-A / 3.4-B / 未定）
4. §4.1 成员关系裁定
5. §5 证据是否已附，附于何处
6. 签署时间、方式、可追溯身份

未完成以上六项，G3 保持 `BLOCKED`。

---

## 7. 本文件明确不做的事

- 不修改任何受保护文件（含 B1 SQL、`_b1_reserve_pilot.py`）
- 不修改 profile、不绕过审批、不构造 stub / 回调 / qualified 类填空
- 不代替 owner 作任何断言
- 不把任何"看起来像"的数据库当作真实部署（r1 的教训）

---

## 8. 待澄清：Dayu 的真实部署是否存在

r1 的误采暴露了一个更前置的问题。截至 2026-11-23 的本机探查：

- 无本地 `psql`、无本地 PostgreSQL 安装
- 运行中的两个 PG 容器：`investment-agent-platform-postgres-1`（pg17，属另一应用）、`agents-anywhere-postgres-next-1`（连 `postgres` 角色都不存在）
- Dayu 相关容器仅一个 8 天前退出的探针
- 无 Dayu 相关 docker volume

**若 Dayu 并不存在正在运行的真实部署，则 G3 的命题没有指向对象，"互认"无从谈起。此时正确结论是 `BLOCKED`，理由不是"缺证据"，而是"缺少被裁定的主体"。**

owner 已答复（2026-11-23）：

- [ ] Dayu 有正在运行的真实部署 → 请指出：主机 / 容器 / 卷 / 连接串
- [x] **没有，只有开发副本与合成测试环境** → G3 改写为"P-REAL 合同的首次定义"，而非"与 synthetic 互认"
- [ ] 有，但不在本机 → 请指出位置，采集需在该处执行

**由此产生的后果：**

1. H0 的答案不再是"找证据"，而是"**被裁定的主体尚不存在**"。G3 的结论从 `BLOCKED(缺材料)` 变为 `RESCOPED(改为首次定义)`。
2. §3 的逐字段比对表**失去比对对象**。其中 §3.1、§3.2 的取值从"必须与真实部署相等"改为"**P-REAL 必须满足的规范**"；§3.3 的 `MUST_DIFFER` 条款失效（没有可比较的另一侧）；§3.4 的版本门槛从"检查"改为"**选择**"。
3. H1–H5 全部转为 P-REAL 的设计约束，不再是外部事实的验收项。
4. 新文档：`preal-definition-draft-r1.md`，承接改写后的 G3。
