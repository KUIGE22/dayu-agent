# P-REAL 安装资产包草案 r1

- 状态：`DRAFT_NOT_ISSUED_NOT_VERIFIED`
- 生成方式：`workspace/tmp/preal_transform.py` 对 B1 synthetic 资产做**声明式逐行转换**
- 校验方式：`preal_lint.py`（独立重放同一组规则，检查磁盘文件）
- 本目录 SQL 尚未经原安装 owner 签发。隔离 PostgreSQL 的实际验证见 §6。

---

## 1. 先更正上一份文档的范围错误

`preal-install-sql-requirements-r1.md` §9-1 写的是"P-REAL 需要一份自己的安装 SQL"。**这个范围错了。**

当前是一个 **9 文件、内容被 SHA-256 钉死的待签发资产包**：

| # | 源文件 | 行数（不含末尾空行） | 主要对象及依赖 |
|---|---|---|---|
| 1 | `staged-o20-b1-recovery-registration.sql` | 468 | schema、2 角色、5 表、3 函数 |
| 2 | `staged-o20-recovery-event-evidence.sql` | 54 | `snapshot_recovery_events_v1` |
| 3 | `staged-o20-consumed-send-intent-binding.sql` | 151 | `sha256_hex_v1` domain、`snapshot_recovery_binding_v1`、`dayu_platform` 绑定表 |
| 4 | `staged-o20-q32-binding-reader.sql` | 62 | `dayu_o20_api` 与 Q32 受限读取函数 |
| 5 | `staged-o20-consume-locks.sql` | 106 | `lock_issued_consumption_source_v1` |
| 6 | `staged-o20-consume-dispatch-codec.sql` | 472 | — |
| 7 | `staged-o20-consume-send-authority.sql` | 212 | `consume_issued_send_authority_v1` |
| 8 | `staged-o20-host-projection-consume-guard.sql` | 195 | 平台投影表、relay 写入口、私有消费 core 与写前守卫 |
| 9 | `staged-o30-consumed-research-result.sql` | 158 | — |

合计 1878 行。**schema 是跨文件共享的命名空间**：文件 3 往 `staged_o20_b1` 里放 domain，文件 2 的函数被文件 3 调用，文件 1 的 `reject_change_v1` 被文件 3 和文件 8 的触发器引用；文件 4 必须在文件 3 的绑定表之后安装，文件 8 必须在文件 7 的原消费函数之后、文件 9 的 O30 之前安装。

此外，`utils/install_shadow_o20_recovery_staging.py` 的 `_PINS` 固定 B1 后继资产（文件 1 单独安装），`_PREAL_PINS` 固定 P-REAL 完整资产集合。任何字节变动都会使安装器拒装。

**所以"安装"= 一份钉住的 9 文件 SQL 包 + 一个持有其摘要的安装器。** 本目录只交付前者。

---

## 2. 本目录内容

| 文件 | 内容 |
|---|---|
| `preal-o20-recovery-registration.sql` | 对应源文件 1，含全部结构变更 |
| `preal-o20-recovery-event-evidence.sql` | 对应源文件 2 |
| `preal-o20-consumed-send-intent-binding.sql` | 对应源文件 3 |
| `preal-o20-q32-binding-reader.sql` | 对应源文件 4；app 只经受限函数读绑定 |
| `preal-o20-consume-locks.sql` | 对应源文件 5 |
| `preal-o20-consume-dispatch-codec.sql` | 对应源文件 6（除文件头外**零改动**） |
| `preal-o20-consume-send-authority.sql` | 对应源文件 7 |
| `preal-o20-host-projection-consume-guard.sql` | 对应源文件 8；F4-a 后继资产，不修改原消费或 binding SQL |
| `preal-o30-consumed-research-result.sql` | 对应源文件 9（除文件头外**零改动**） |
| `manifest.json` | 逐文件记录来源/输出摘要、行数、替换命中次数，并单列安装依赖顺序 |
| `preal_lint.py` | 独立校验器 |

每个 SQL 文件顶部有 5 行文件头，记录源文件名、源摘要与变更摘要。文件头之外的正文可按第 3 节的规则逐行复核。

在原发行、B1 前置和原 Q31 写入入口准备好后，九文件依赖顺序为 **1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9**，见 §1 的编号；`manifest.install_order`、lint 的 `INSTALL_ORDER` 与安装器 `_PREAL_PINS` 固定相同顺序。

reader 将会话 `app.tenant_id` 转为 UUID 后比较；大写十六进制与同一租户的小写形式等价，不同 UUID 仍拒绝。app 仍只获 API 函数 EXECUTE，没有 binding 表 SELECT。

---

## 3. 声明的转换（全部逐行可核对）

### 3.1 名称替换

| 源标识 | 目标标识 | 影响面 |
|---|---|---|
| `staged_o20_b1` | `o20_f_runtime` | schema、domain 和函数引用 |
| `staged_o20_host_relay` | `o20_host_relay` | relay 身份与权限 |
| `staged_o20_job_recovery` | `o20_job_recovery` | recovery 身份与权限 |
| `B1_SCOPE_DENIED` | `PREAL_SCOPE_DENIED` | 作用域拒绝 |
| `B1_SOURCE_INTEGRITY` | `PREAL_SOURCE_INTEGRITY` | 来源完整性错误 |
| `B1_INPUT_INVALID` / `B1_TX_MODE` | `PREAL_*` | 输入与事务模式错误 |
| `B1_IMMUTABLE` / `B1_INSTALL_ACL_INVALID` / `B1_INSTALL_PREDECESSOR_INVALID` | `PREAL_*` | 不可变、权限与前驱错误 |

逐文件非零命中次数见 `manifest.files[].substitutions`，lint 独立从源文本重算，不信任生成器计数。

### 3.2 结构变更（仅文件 1，实现 I16 单租户 → 多租户）

| 行 | 变更 | 理由 |
|---|---|---|
| `singleton boolean NOT NULL CHECK (singleton IS TRUE),` | **删除** | 单行账本标记，多租户下无意义 |
| `PRIMARY KEY (singleton),` | → `PRIMARY KEY (tenant_id),` | 主键改为租户 |
| `UNIQUE (installation_id),` | **删除** | 同一部署的 N 个租户共用一个 `installation_id`，全局唯一会使第 2 个租户注册失败 |
| `PERFORM l.singleton FROM …` | → `PERFORM l.tenant_id FROM …` | 该 PERFORM 只为 `FOR SHARE OF l` 提供表达式 |
| `l.singleton AND `（2 处 WHERE） | **删除** | 不再需要单行限定 |
| `GRANT UPDATE (singleton)` | → `GRANT UPDATE (tenant_id)` | 列授权随主键列迁移 |

### 3.3 profile 约束

| 源 | 目标 |
|---|---|
| `CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')` | `CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$')` |
| `l.profile = 'ISOLATED_B1_FIXTURE_ONLY'` | `l.profile ~ '^DAYU_PRODUCTION_V[0-9]+$'` |

表 CHECK 与 relay 账本查询均使用相同**模式约束**。账本与投影只增，`deny_change` 触发器 `ENABLE ALWAYS`；profile 取值的 owner 决定仍见上级清单。

### 3.4 注释更正

5 处过时注释（含"B1 只在独占合成数据库…"、"after B1 registration"等）改写为 P-REAL 表述。纯注释，不影响语义。

---

### 3.5 前驱表的目录查询

文件 1 的 Q29 不可共存触发器检查使用 `to_regclass` 查找原表。在表名缺失时，前置断言继续按 `55000/PREAL_INSTALL_PREDECESSOR_INVALID` 拒绝安装。B1 原 SQL 和触发器检查的适用条件沿用原值。

## 4. lint 证明了什么、没证明什么

`preal_lint.py` 独立重新声明同一组规则，然后验证磁盘上的文件：

| 检查 | 性质 |
|---|---|
| 输出正文 == 规则作用在源文本上的结果 | **证明差异恰好等于声明的变更**，无一字节是手写臆造 |
| 无残留 `staged_o20_b1` / 两个旧角色名 / `ISOLATED_B1_FIXTURE_ONLY` / 7 个 `B1_*` / `singleton` | 证明改名穷尽 |
| 源文件中每个 64 位十六进制摘要常量在输出中计数不变 | 证明 8 个平台函数/触发器摘要未被篡改 |
| 保留的平台标识仍在包内 | 证明没有误删 |
| 清单恰含九份已声明资产，每份只出现一次，安装顺序与声明相同 | 核对包内清单项的覆盖、唯一性和依赖顺序 |
| 来源行数、输出正文行数、全部替换及删除计数与清单一致 | 检出旧计数、漏记规则或伪造计数；行数按 `split("\n")` 计入末尾空行 |
| 清单中的来源名称和摘要、文件头来源摘要与实际来源一致 | 核对每份输出对应的原文件字节 |
| 输出文件原字节摘要与 `manifest.json` 一致 | 核对每份输出的固定摘要 |

**静态校验本身不覆盖：**

- **SQL 能在 PostgreSQL 16.14 上执行成功。** 实测见 §6。
- **语义正确。** lint 只保证"改的正是声明要改的"，不保证声明本身对。
- **多租户改动的行为。** 两租户的授权、读取和撤销实测见 §6。
- **`FOR SHARE OF l` 的列权限。** 实际恢复锁函数的调用结果见 §6。

---

## 5. 未决事项

### 5.1 本包刻意保留未改的平台侧标识

| 标识 | 位置 | 为什么不改 |
|---|---|---|
| `staged_o20_consumed_send_intent_bindings_v1` | `dayu_platform` 表 | 平台侧对象，被钉住的安装器断言与集成测试引用 |
| `staged_o20_no_send_guards_v1` | `dayu_platform` 函数 | 其函数体摘要被文件 1 的安装前置断言钉死；改名会连带改变依赖清单 |
| `staged_q30_dispatch_v1` | `dayu_platform` domain | 同上 |

**这三项需要 owner 裁定。** 目前生产库里会是 `o20_f_runtime` schema 配 `dayu_platform.staged_o20_*` 对象，命名不一致。

### 5.2 隔离草案安装器与正式签发

`dayu.investment.storage.o20_profile_schema` 保留既有 B1/P-REAL 摘要，为隔离安装和 init 提供唯一产品入口；`utils/install_shadow_o20_recovery_staging.py` 仅保留 Q32 候选工具。产品模块核对预期数据库名、集群系统标识、数据库 OID、服务器版本、有序资产摘要和安装后目录权限，包内 SQL 与本草案逐字节一致。`install_preal_o20_recovery_draft` 保留原重复安装拒绝；init 的 `ensure_preal_o20_profile_schema` 只在首次安装执行固定 SQL，已安装时严格读回原函数体与 ACL，不修复漂移。缺身份、缺前驱或后段失败时整笔回滚；静态 lint 不替代数据库验证。正式签发仍待验收。恢复读取器仍需明确选择 B1 或 P-REAL，对应 `staged_o20_b1` 和 `o20_f_runtime` 的同名入口。

### 5.3 F4-a 与尚未接线的 F4-b

多租户取舍已由上级 `DECISION-CHECKLIST.md` 的部署前确认节记录；固定摘要不构成资产签发。

F4-a 只交付 SQL 半边：投影保存 12 个 Host 字段，强制 RLS/FORCE RLS、ALWAYS `deny_change/deny_truncate`，仅 function owner 可 SELECT/INSERT；relay 无直接表权限，只能 EXECUTE 受限写入口。relay 对已有 key 先读再逐项比较，忽略数据库生成的 `recorded_at`；相同返回 `REPLAYED`，漂移以 `55000/O20_HOST_PROJECTION_CONFLICT` 拒绝，避免 epoch、ordinal 或叶摘要漂移被 INSERT 的 CHECK 提前分类为 `23514`。缺 key 时仍 INSERT ON CONFLICT 后读回比较，以处理并发首写。原消费函数改名为私有 core 并撤销非 owner EXECUTE；新守卫在调用 core 的首条 UPDATE 前比对 12 字段，缺失或不符即拒绝，原四写语义不变。

**F4-b 未接线且仍 BLOCKED**：Host 捕获、Service 编排及 relay 独立 DSN 归属尚未由 owner 裁定，不修改 Host、runtime broker 或 `dayu-cli init` 插件链。测试的 relay 投影是合成数据，不是 native Host 来源证明。实际接线必须依次确认 Host SQLite COMMIT → 提交后冷读 → relay 投影提交（ACK 未知则新连接精确重放）→ consume；投影成功而 consume 失败时保留投影，不得重写 Host 事实。

---

## 6. 隔离 PostgreSQL 验证

| # | 验证 | 状态 |
|---|---|---|
| V1 | 在干净 PG 16.14 上安装成功，末尾隔离断言通过 | 基础八文件已通过，Q32 reader ACL 由安装器读回；新增 F4-a 守卫须由本轮测试另行验证 |
| V2 | 每条前置断言构造违反场景，确认错误码 | 部分覆盖，已验证缺前驱、30 种会话或目录异常、8 个固定函数正文各自漂移，以及 Q29 和 Q30 分别缺失时的拒绝和回滚 |
| V3 | 第二次安装必须失败 | 通过，原登记 SQL 拒绝重复安装 |
| V4 | 安装后 `UPDATE`/`DELETE`/`TRUNCATE` 五表全部被拒 | 通过，五表均有合成记录，15 次写操作被拒 |
| V5 | 多租户：同一库注册两个 tenant，均成功 | 通过，两个租户共用安装 ID，分别通过实际恢复锁和只读快照；错租户请求被拒，撤销一租户后另一租户仍可读取 |

测试入口为 [test_b0_preal_install_draft.py](../../../../tests/integration/investment/test_b0_preal_install_draft.py)。真实恢复登录在对应租户上下文内成功调用锁函数，所有者只有账本 `tenant_id` 的列级 UPDATE 权限。该登录是共享恢复角色，实测覆盖会话租户与请求租户不一致时的拒绝。正式环境仍需落实 [P-REAL 规范](../preal-definition-r2.md) §9-5 的租户上下文注入和凭据边界。V2 尚未逐条覆盖，owner 签发、正式接线与原生 Host 来源验收仍待完成。

V2 实测保留 `55000/PREAL_INSTALL_PREDECESSOR_INVALID` 和 `55000/PREAL_INSTALL_ACL_INVALID` 的区分。目录用例先在同一隔离库验证原登记 SQL 能安装并完整回滚，再逐条构造违反场景。每个场景都检查回滚后无目标 schema 或角色残留，八条摘要用例还逐个读回原函数定义。另在独立 PostgreSQL 17.10 实例实测安装器版本拒绝，未创建目标 schema 或角色。该验证覆盖安装器入口，SQL 文件内的版本断言仍保留。在隔离 16.14 实例上，分别给出与真实集群系统标识或数据库 OID 不符的预期值，安装器均在建对象前拒绝。正式安装需从独立部署记录取得这两个预期值。

**V2 的三条不可构造断言（2026-11-24 核对）：**

| 断言 | 位置 | 为何无法构造 |
|---|---|---|
| `server_version_num <> '160014'` | sql:10 | 只读，PG 16 上真值恒为 `160014`。安装器层已实测拒绝；SQL 内断言只能由版本不匹配的实际实例触发 |
| `pg_control_system()` 返回零行 | sql:14 | 对超级用户恒有返回。构造需撤销自身权限，会破坏同事务内后续断言 |
| `pg_database` 中当前库不存在 | sql:15 | 逻辑上不可成立 |

另有一条独立负例：`ct_q029_transition_evidence_exact` 不得存在（sql:44–45），与 :35–43 的两条正向断言互斥。该项已在测试矩阵中覆盖，与"Q29/Q30 guard 缺失"是不同场景。

**因此 V2 的完成度上限是"所有可构造的负例均已覆盖"，不是"逐条覆盖"。本项不应标为完全通过**，owner 签发时应知悉上述三条的不可构造性。

同一合成调用已通过 `o20_f_runtime` 消费、提交确认丢失、P-REAL 只读恢复入口、独立重开 F 和原 O01/Q31 投影重放。Q32 首次导入需要 INSERT 权限。隔离测试确认默认权限在目标表返回 42501 且无残留；夹具在插入事务内仅对写入器显式列出的 21 个字段授予并撤销列级 INSERT，并在 PostgreSQL 实际提交后断开写连接、注入确认丢失。新连接用默认权限精确重放，核对导入标识和五条回执的原字节及摘要。正式首次写入的授权入口仍待接入。另一租户只有签发事件，读不到消费绑定。正式服务接线及原生 F 来源证明仍待验收。

同一受保护 O08 Q0 合成用例已在 P-REAL 草案配置下跑到人工确认，覆盖实际提交 ACK 丢失、独立只读恢复、原 O01/Q31/Q32、评估与估计成本、原 O15 结算和签名实际成本。整链由隔离夹具提供 Q32 首次写入权限。

---

## 7. 复现方式

```bash
python3 -I docs/reviews/g3-profile-mutual-recognition-20261123/preal-install/preal_lint.py
```

该命令在当前工作树重放第 3 节的转换规则，并核对安装资产的摘要。第 3.5 节是在原生成脚本产物上补充的草案改动。
