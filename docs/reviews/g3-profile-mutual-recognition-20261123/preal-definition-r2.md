# P-REAL 首次定义（r2）

- 状态：`R2_FOR_OWNER_ACCEPTANCE`（2026-11-23）
- 取代：`preal-definition-draft-r1.md`
- 承接：`owner-ruling-draft-r2.md` §8（owner 于 2026-11-23 确认：无真实部署）
- 定位：G3 从"真实部署 profile 与 synthetic B1 互认"改写为"**正式部署 profile 的首次定义**"
- 决策依据：D1–D7 已由 owner 确认（2026-11-23），见 §2

---

## 0. 修订记录

### r2 增补 P22（2026-11-24，实测驱动）

第四轮验证实测到：在 `read committed` 事务内调用 `snapshot_recovery_registration_v1` 被 PostgreSQL 以 `25001 / PREAL_TX_MODE` 拒绝，因为隔离级别不能在事务中途切换。

这不是实现缺陷，而是**两个原语的事务契约互斥**的必然结果：

| 原语 | 事务契约 |
|---|---|
| `consume_issued_send_authority_v1` | `read committed`，可写 |
| `lock_recovery_registration_v1` | `read committed`，可写 |
| `snapshot_recovery_*`（4 个） | `repeatable read` + `read_only = on` |

**消费与 lock 可以在同一事务；消费与 snapshot 不能。** 这条约束原先只隐含在 P7/P8 的隔离级别要求里，没有写成条目，容易被实施者当作可以合并的事务。

生产代码当前是正确的（`dayu/services/internal/o20_recovery_comparison.py:120` 自开 `REPEATABLE READ` 连接与事务），但没有规范条文阻止将来有人合并。因此补 P22。

**本条在 D1–D7 确认时不存在**，由实测补充，需 owner 一并接受。

### r2（2026-11-23）

1. D1–D7 全部由 owner 确认，§2 从"待决定"改为"已确认"。
2. §4 中所有占位符按 D2/D3 落实：`<前缀>_job_recovery` → `o20_job_recovery`，`staged_o20_*` → `o20_*`，schema → `o20_f_runtime`。
3. 新增 §4.5 名称映射表，使每条断言的证据仍可回溯到 B1 SQL 行号，同时规范本身使用 P-REAL 名称。
4. 新增 §9：D1–D7 **未覆盖**的残留项。这些不是遗漏的选项，是确实还缺的取值。

### r1

初稿，提出 D1–D7 并给出推荐值。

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

## 2. 已确认决策（D1–D7）

| # | 决策 | 确认值 | 确认日 |
|---|---|---|---|
| D1 | PostgreSQL 版本 | **16.14**（`server_version_num = 160014`） | 2026-11-23 |
| D2 | 角色体系 | 平台级保留 `dayu_platform_*`；两个 O20 角色 → `o20_host_relay` / `o20_job_recovery` | 2026-11-23 |
| D3 | Schema 名 | **`o20_f_runtime`** | 2026-11-23 |
| D4 | 隔离不变量 | §4.1 八条全部保留，无例外 | 2026-11-23 |
| D5 | F 存储 | 现在只定路径根、属主 UID/GID、权限位；其余随 G1 定 | 2026-11-23 |
| D6 | 部署形态 | 容器，独立 PG 实例 | 2026-11-23 |
| D7 | 认证方式 | scram-sha-256，仅容器内网，DB 端口不映射到宿主 | 2026-11-23 |

### D1 — PostgreSQL 版本

**已确认 16.14。** 理由：现在没有存量部署，选择权完全在手上，应当选**让已接受合同继续有效**的那一侧，而不是先选版本、再回头返工约 470 行 SQL 的目录语义。

> **已知并接受的代价：** PG16 支持期至 2028-11；`160014` 为精确 minor 钉死，每次小版本安全更新都需同步修改 `sql:11` 与 `_b1_reserve_pilot.py:18` 并重新验证。
> **后续动作：** 若未来升级到 17.x，需重新验证 B1 SQL 中全部目录依赖构造（`aclexplode` / `acldefault` / `pg_auth_members` 列集 / `pg_policy.polpermissive` / `tgtype` 位编码 / `pg_control_system()` 权限 / `SET row_security` 在 SECURITY DEFINER 下的求值），并修订 P18。

### D2 — 角色体系

| 角色 | 属性 | 职责 |
|---|---|---|
| `dayu_platform_function_owner` | NOLOGIN，七属性全否，零成员关系 | 全部 `SECURITY DEFINER` 函数的所有者 |
| `dayu_platform_app` | LOGIN | 业务写入 |
| `dayu_platform_audit` | LOGIN | 审计读取 |
| `dayu_platform_system_executor` | LOGIN | 系统执行 |
| `o20_host_relay` | LOGIN NOINHERIT | relay 投递 |
| `o20_job_recovery` | LOGIN NOINHERIT，零成员关系 | Recovery reader |

### D3 — Schema 名

**已确认 `o20_f_runtime`。**

**不能**沿用 `staged_o20_b1`：除命名误导外，若将来在同一实例验证 synthetic，同名 schema 会直接冲突（B1 安装前置断言该 schema 不存在）。

### D4 — 隔离不变量

§4.1 的八条会话不变量**全部保留**。这些与实例无关，没有放宽的理由；删任何一条都在削弱 synthetic 唯一验证过的东西。

### D5 — F 存储

现在只定：路径根、属主 UID/GID、权限位。
来源证明、`StableReadFactsV1` 九元组的采集时机等，G1 关闭时一并确定。

### D6 — 部署形态

容器，独立 PG 实例。

> **关键约束：不得复用 `investment-agent-platform` 那个库**——它是另一个应用的数据库（47 张表、单 `public` schema、超级用户 `investment`），与 Dayu 无任何交集。必须另起专用实例。

### D7 — 认证方式

scram-sha-256，仅容器内网，DB 端口不映射到宿主。

> peer 认证跨容器需共享 socket 卷，多一个活动部件却没换来实际隔离收益——网络已隔离。
> **兼容性说明：** B1 建角色使用 `PASSWORD NULL`，但 P9–P12 的断言只检查 `rolcanlogin` 与七个权限属性，**不检查密码是否存在**，因此改用 scram 不违反任何一条规范。

---

## 3. P-REAL 的分层

P-REAL **不能**整体定义，因为它的三部分依赖状态不同：

| 层 | 内容 | 状态 |
|---|---|---|
| **P-REAL-core** | 版本、角色、schema、会话不变量、隔离、认证 | **本文件 §4 已给出全部取值** |
| **P-REAL-delivery** | relay 如何实际交付 F 及来源证据 | **BLOCKED on G1** |
| **P-REAL-history** | 历史 origin / 祖先 closure 的离线可复核导出 | **BLOCKED on G2** |

**G3 改写不等于 S2 解除阻塞。** S2 仍受 G1/G2 约束（`plan-r2.md:151–154`）。P-REAL-core 可以先定，但完整正式运行入口仍需要 G1/G2 的合同被 owner 接受。

G1 / G2 的草案骨架见：
- `docs/reviews/g1-g2-contract-drafts-20261123/g1-relay-delivery-contract-draft-r1.md`
- `docs/reviews/g1-g2-contract-drafts-20261123/g2-history-export-contract-draft-r1.md`

---

## 4. P-REAL-core 规范条目

以下每一条都是可验收的断言。部署后逐条采集证据。

### 4.1 会话不变量

| # | 断言 | 依据 |
|---|---|---|
| P1 | snapshot 调用时 `session_user = 'o20_job_recovery'` | sql:375 |
| P2 | snapshot 调用时 `current_user = 'dayu_platform_function_owner'` | sql:375 |
| P3 | `current_setting('role') = 'none'` | sql:376 |
| P4 | `pg_my_temp_schema() = 0` | sql:376 |
| P5 | `current_setting('session_replication_role') = 'origin'` | sql:376 |
| P6 | `current_setting('app.tenant_id')` 经 `::uuid` 转换后等于请求的 tenant（**大小写不敏感**，实现是 UUID 值比较，非文本逐字比较） | sql:383 |
| P7 | snapshot 事务 `repeatable read` + `read_only = on` | sql:389 |
| P8 | lock 事务 `read committed` + `read_only = off` | sql:301 |
| P22 | **消费与 snapshot 不得共用事务。** 消费在 `read committed` 事务提交后，snapshot 必须以新连接、新事务、`repeatable read` + `read_only = on` 开启。在 `read committed` 事务内调用 snapshot 必须返回 `25001 / PREAL_TX_MODE`；四写后同事务内取 snapshot 属违反本条的构造，不存在合法路径。消费与 **lock** 共用事务则不受限制（两者同为 `read committed`） | 实现：`_o20_recovery_reader.py:48` 守卫 + `o20_recovery_comparison.py:120`；实测：`PREAL-CORE-VERIFICATION-RECORD.md` §0.4 |

### 4.2 角色形态

| # | 断言 | 依据 |
|---|---|---|
| P9 | `o20_job_recovery` 为 `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls | sql:289–291 |
| P10 | `o20_job_recovery` 在 `pg_auth_members` 中零行 | sql:291 |
| P11 | `dayu_platform_function_owner` 为 NOLOGIN，七属性全否，`pg_auth_members` 中零行 | sql:18–20 |
| P12 | `dayu_platform_app` / `_audit` / `_system_executor` 均存在，且都不是 owner 的成员 | sql:21–22 |
| P13 | `o20_host_relay` 为 `LOGIN NOINHERIT`，非 super/createrole/createdb/replication/bypassrls | sql:80–81 |

### 4.3 结构不变量

| # | 断言 | 依据 |
|---|---|---|
| P14 | `o20_f_runtime` 下全部 O20 表 `ENABLE` + `FORCE ROW LEVEL SECURITY` | sql:184–187 |
| P15 | 上述表带 `BEFORE UPDATE OR DELETE` 与 `BEFORE TRUNCATE` 拒绝触发器，且 `ENABLE ALWAYS` | sql:188–193 |
| P16 | 全部 `SECURITY DEFINER` 函数 `proowner = dayu_platform_function_owner`，`proconfig` 含 `search_path` 与 `row_security=on` | sql:270–271 |
| P17 | `o20_job_recovery` 对 `o20_f_runtime` 仅有 `USAGE`、无 `CREATE`，对表及列零权限，仅对 **4 个** snapshot/lock 函数有 `EXECUTE`（`lock_recovery_registration_v1`、`snapshot_recovery_registration_v1`、`snapshot_recovery_events_v1`、`snapshot_recovery_binding_v1`） | sql:435–439 + event-evidence:58 + binding:155 |
| P18 | `o20_*` 角色对 `dayu_*` schema 的 `USAGE` 为零；对表、列、序列授权为零。**Trigger 函数除外**——安装 SQL 自身的隔离断言明确排除 `prorettype='trigger'`（sql:466），PUBLIC 默认 EXECUTE 因而保留 | sql:441–467 |

### 4.4 版本与实例

| # | 断言 | 依据 |
|---|---|---|
| P19 | `server_version_num = 160014` | sql:11 |
| P20 | `pg_control_system().system_identifier` 记录入 `install_ledger` | sql:90 |
| P21 | `database_oid` / `database_name` 记录入 `install_ledger`，且运行时交叉校验 | sql:91–92, 250 |

### 4.5 名称映射（证据可回溯）

本规范的断言编号与 r1 / B1 SQL 的编号不同（r2 在 4.2 末尾插入 P13，其后整体后移）。对照如下：

| P-REAL 名称 | B1 synthetic 名称 | 依据 |
|---|---|---|
| `o20_f_runtime` | `staged_o20_b1` | D3 |
| `o20_host_relay` | `staged_o20_host_relay` | D2 |
| `o20_job_recovery` | `staged_o20_job_recovery` | D2 |
| `dayu_platform_function_owner` | 同名 | D2（不变） |
| `dayu_platform_app` / `_audit` / `_system_executor` | 同名 | D2（不变） |

| r1 编号 | r2 编号 |
|---|---|
| P1–P12 | P1–P12（内容不变，仅角色名落实） |
| P13–P14 | P14–P15 |
| P15–P17 | P16–P18 |
| P18–P20 | P19–P21 |
| —— | **P22（r2 增补，2026-11-24，无对应 B1 编号）** |

> `依据` 列引用的 `sql:` 行号指向 B1 SQL。该文件描述的是 synthetic 安装，**不是 P-REAL 的安装脚本**（见 §9-1）。行号仅用于表明每条断言的来源与原始校验逻辑。

---

## 5. P-REAL 与 synthetic 的关系：蕴含，不是并列

**P-REAL ⊇ ISOLATED_B1_FIXTURE_ONLY 的全部隔离属性。**

- P-REAL **必须**满足 P1–P18（安全属性，与实例无关）
- P-REAL **不**继承 synthetic 的：profile 字面量、实例身份、角色名前缀、schema 名

这个改写保住了 synthetic 的价值——它验证过的隔离属性直接成为正式环境的规范，不需要重新论证。失去的只是"实例身份相同"这个本来就不该追求的目标。

---

## 6. 验收路径

1. ~~本文定稿，owner 接受 D1–D7~~ —— **已完成，2026-11-23**
2. 解决 §9 的残留项（至少 9-1、9-2 必须在部署前确定）
3. 按 P-REAL-core 实际部署**第一次正式实例**
4. 用 `owner-ruling-draft-r2.md` §5.1 的 anchor 格式采集 F1–F10（此时 `target` 字段终于有真实指向）
5. 逐条比对 P19–P21 与 P9–P18
6. 有偏差 → owner 裁定是修部署还是修规范。**不允许**由实施者自行选择让偏差"通过"
7. P-REAL-core 标记 `ACCEPTED`；P-REAL-delivery / history 仍等 G1/G2

`python -m utils.observe_preal_topology` 读取指定 Docker 上下文中的容器、镜像、网络、数据卷和数据库。运行时须提供 `--context`、`--container-id`、`--image`、`--network-id`、`--volume` 和 `--database`。它两次核对容器和数据库锚点，并采集 F1–F3、内部网络、宿主端口和 PostgreSQL 数据卷观测。其 SCRAM 文件检查须结合独立客户端的实际握手验收。正式记录还依赖采集方身份、其他 F4–F10 原件与签收。

`--require-catalog` 在同一数据库锚点采集 F5–F7，并核对 P9–P13 与 P-REAL schema。结果中的 `collection_session` 是采集连接的外层身份。F4 的实际恢复调用事务和函数内身份需单独核验。

F4 采集入口 `utils.observe_preal_recovery_session.observe_preal_recovery_session` 接受已绑定租户的恢复连接，观察原快照或锁调用前后的同一会话。它以原资产正文 SHA-256、数据库实际函数所有者、`SECURITY DEFINER` 和成功返回登记核对函数内身份。实测字段记录连接外层身份。将数据库 OID 和启动时间与独立采集的集群锚点对齐，可归档为同一实例证据。

F8–F10 采集入口位于 `utils.observe_preal_host_storage`。F8 使用独立提供的 Host PID、启动时间和启动宿主标识来核对实际进程。F9–F10 使用配置的绝对存储根和授权父键冷读原 F，对齐数据库中已持久化的 F 与来源摘要，并记录同一文件描述符对应的文件系统和九项稳定事实。正式记录还需独立提供获批的 Host、存储根和 G1/G2 材料。

`utils.prepare_preal_evidence_bundle.prepare_preal_evidence_bundle` 以独立指定的目标、业务父键和原摘要合并采集记录。每个包要求同一 PostgreSQL 集群、数据库 OID 和启动时刻，以及同父键的一次快照和一次锁调用。输出包含输入记录和规范 JSON 的 SHA-256，状态为待独立复核。责任方沿用本节的正式签收要求。

第 6 步是这份文档里唯一不可省略的纪律。偏差的处理方式如果交给实施者，前面所有条款都会退化成自证。

---

## 7. 开放问题（非 D1–D7 覆盖范围）

| # | 问题 | 影响 |
|---|---|---|
| Q1 | G1 / G2 合同何时由 owner 接受 | 决定 P-REAL-delivery / history 能否开始 |
| Q2 | 备份与恢复策略（`install_ledger` 一旦写入不可变） | 影响部署前的规划 |
| Q3 | tenant 生命周期（创建/销毁）与 `app.tenant_id` 的注入路径 | 影响 P6 的可实现性 |
| Q4 | F 文件的来源证明（谁写、谁读、如何留下可复核痕迹） | 与 G1 重叠 |
| Q5 | 首个 tenant 从哪来（全新空库 vs 从开发副本迁移） | 影响是否需要一次性迁移脚本 |

---

## 8. 本文件明确不做的事

- 不部署任何东西
- 不修改 B1 SQL 或 `_b1_reserve_pilot.py`
- 不声称 P-REAL 已成立——它要通过"部署 + 采集 + 比对"才算成立
- 不解除 S2 的阻塞（G1/G2 仍未决）
- 不代替 owner 作任何断言

---

## 9. D1–D7 未覆盖的残留项

D1–D7 回答的是"版本、命名、隔离、存储、形态、认证"。以下六项**不在其中**，且都必须在部署前有确定值，否则 P-REAL-core 无法安装。

> 每项的推荐值、理由与代价见 `preal-install-sql-decisions-r1.md`。推荐不等于裁定，仍需 owner 逐项确认。

### 9-1 P-REAL 的安装脚本尚不存在（最高优先）

B1 SQL 无法用于正式部署，有三条硬性阻断：

| 阻断 | 位置 |
|---|---|
| 断言 `staged_o20_b1` schema 不存在，且 schema 名硬编码 | sql:16 |
| 断言两个 `staged_o20_*` 角色不存在，且角色名硬编码 | sql:17 |
| `install_ledger.profile` 硬编码 `CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')` | sql:101 |

**结论：P-REAL 需要一份自己的安装 SQL。** 它不能由实施者"改几行"产生——按 `plan-r2.md:25`，那属于用 stub 填空。它必须由原安装 owner 出具或明确授权。

需求清单见 `preal-install-sql-requirements-r1.md`（I1–I27）。其中两条比改名严重得多：

- **单 tenant 结构**：`install_ledger` 主键为 `(singleton)` 且 `CHECK (singleton IS TRUE)`（sql:86, :103），全表只能一行 —— 一个库只能挂一个 tenant。多 tenant 需重排主键与 `UNIQUE (installation_id)`。
- **对 `dayu_platform` 的六函数摘要依赖**：sql:23–55 把六个函数体的 SHA256 钉死，空库装不上。

**r1.1 追加：范围不是"一个 SQL 文件"。** `staged_o20_b1` 是跨 5 个文件共享的命名空间，且安装器把 6 个文件的内容摘要写死在 `_PINS`（`utils/install_shadow_o20_recovery_staging.py:11–18`）。正确交付物是"7 文件钉死资产包 + 持有其摘要的安装器"。

草案已按该范围产出，安装和恢复路径已在隔离 PostgreSQL 16.14 上执行合成回归。验证项目、测试范围和未决项见 [安装资产包 §6](preal-install/BUNDLE-r1.md#6-隔离-postgresql-验证)。正式签发及独立部署身份验收仍待完成。

### 9-2 `install_ledger.profile` 的取值

D1–D7 未命名 P-REAL 的 profile 字面量。`owner-ruling-draft-r2.md` §3.5 把它标为 `REDEFINE`，至今未取值。

需要 owner 给一个字符串，并与 synthetic 的 `ISOLATED_B1_FIXTURE_ONLY` 明确区分。

### 9-3 四个标识字段的生成规则

`owner-ruling-draft-r2.md` §3.5 列为 `REDEFINE`，本次未决：

| 字段 | 类型 | 缺什么 |
|---|---|---|
| `workspace_scope` | 32B | 生成规则与签发主体 |
| `database_slot` | 32B | 同上 |
| `resource_scope` | UUID | 同上 |
| `scope_generation` | UUID | 同上 |
| `directory_sha256` | 32B | 计算范围（含/不含哪些文件、是否含路径） |

### 9-4 D5 留下的三项

路径根、属主 UID/GID、权限位——D5 说"现在定"，但本文件没有给出具体值。这三项需要 owner 给数值，不是给方向。

### 9-5 `app.tenant_id` 的注入路径

P6 要求该 GUC 逐字等于请求 tenant，但没有定义谁设置、在哪个事务边界设置、$ 上限如何防注入。与 Q3 重叠。

### 9-6 容器的具体约束

D6 定了"容器，独立 PG 实例"，但以下未定：

- 镜像来源与固定方式（是否按 digest 钉死）
- 数据卷的宿主路径与备份挂载
- 容器内 UID/GID 与 `o20_*` 角色的 OS 层对应（影响 G1 的 peer 凭据方案）

---

**以上六项未全部确定前，P-REAL-core 保持在 `SPEC_INCOMPLETE`，不得进入部署。**
