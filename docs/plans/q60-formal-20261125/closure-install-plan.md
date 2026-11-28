# Q60 正式执行闭包调查与最小落地序列

## 1. 范围、状态及关键结论

2026-11-25，只读源码/原件调查；本片唯一写入为本文件。不运行 PostgreSQL，不改代码、F0、tests、既有清单、固定 staged/PREAL 字节或其他写者文件，不 stage/commit/push。下表摘要是调查时的原件身份，不替主线程刷新 F0 安装源封存。

**状态：执行来源可追溯，但正式安装仍为 CONTRACT_BLOCKED；本文件不是可执行安装清单。**
最新 owner 已允许显式扩展目录，故“原 F0 不能修改”不再是阻断理由。剩余问题是授权只覆盖声明新增 schema/table/function，仍不允许替换 lease/ARC 守卫或放宽既有 ACL；而真实 Q60 闭包需要原 ARC 扩展、合法 F/E 来源与不同 public head/M3 history 准入。目录并集不能制造缺失字段、权限或 I 回执。

最重要的三个直接结论：

1. **不能从 public0008＋private0009，仅靠新增对象得到原闭包。** P1:2044 的 Q01 FK 和 P1:2151 的 invocation FK 均引用原 ARC 的 original_invocation_attempt_id/fence/token_sha256。原0008没有这些列，也没有该精确唯一键。新 namespace、目录过滤、声明新表不能为既有 ARC 增列。
2. **真正 0010 是可复用真源，但不是纯目录扩展。** `_f0_upgrade_ddl.py:87-108` 依次安装 lease 后继守卫、创建/标记 F/E、扩展 ARC、安装 ARC 后继守卫、Q01、O01、父表安全与 B1。这些不能拆出绕过原准入冒称“真正 F0”。当前约束下不能自行执行整条0010；需明确接纳这组原版受控变更，或另行设计非原闭包方案。
3. **即使真正 F0 安装完成，旧诊断 v6 权限补丁仍不能直接复用。** `job-owner-access.sql:24-36` 要求四张 Job 父表仅一条 app 策略、F-owner 无任何 UPDATE；真正 F0 的 `_f0_parent_security.py:18-30` 已安装 restrictive lock-only 策略并授精确 UPDATE(version)。原补丁必然不满足前置条件，且其新增旧表 SELECT 和 owner SELECT 策略不自动获批。新目录契约不能掩盖此运行权限差异。

## 2. 直接依赖图：结构与执行分开

```text
真实原八 revision -> public0008 + 独立 M3 private0009
  └─ [缺少：获批的原版 F0 authority/guard/head 共存契约]
      -> authority carrier + owner-controlled anchor + P + durable migration attempt
      -> 真正0010：lease后继 / F,E / ARC扩展+守卫 / Q01+O01 / B1 / Alembic CAS / B,F,E,I
          ├─ Q01 agent_run_outcome_commits
          └─ 原 ARC 精确 authority 列组与唯一键
                 ↑ Q69 -> safety receipt -> invocation result -> Q01
                 ↑ invocation 精确原 ARC FK

P1 结构/索引/FK/RLS/权限（排除 F0 已有 Q01 和五张原父表）
  -> 原生395（codecs、不可变/内容/转换守卫、原 ledger writers）
  -> v6 001 schema -> 002 codecs -> 003 auth -> 004 requests -> 005 execution
       -> 006 finalizer -> 007 grants（必须一根事务，不暴露临时 PUBLIC）
  -> 正式化后的 Job 读取/锁权威（不是 job-owner-access 原诊断补丁）
  -> 原 O44 后继、fill config/source、BUY admission/fill、O14/O15
  -> 原 outcome cut/final + cost/knowledge guards + full34 policy + calibration
  -> Q53 common_outcome_snapshots 与 outcome evidence/portfolio views
  -> Q68 input seal / pending / billing / assessment / continuation / incident / settlement
  -> external gate / bounded pause / eligible v2 + Q84/O45 / human review
  -> P09 history/recovery/observation + aggregate/composed thresholds
  -> Q69 precedence evidence
  -> P09 publication + 原 ACK writer + published brief read
  -> Q60 human_decision_briefs
  -> M3 require_q60 / require_target / register / record（原 ACK 语义）
```

这不是把 Q60 的三个 CREATE TABLE 排序即可解决的任务：P1:55/62/70/71 分别为 Q53/Q60/Q68/Q69。
结构清单中68张表、316FK、2610块仅为 FK 可达闭包，不包含例程依赖、零历史 head 表、触发器或权限闭包。

进一步直接文本核查：原生395引用的 P1 表中，至少 `settlement_knowledge_heads`、
`shadow_admission_reservation_memberships`、`shadow_fee_accruals`、`shadow_ledger_postings`、
`shadow_order_events` 不在68张结构表内。将已追踪 SQL 来源的显式引用与68张表并集并递归 FK，
得到84张 P1 表的**词法候选集合**；剩余四张为 invocation events、model budget effects、
quant decision disposition events/projections。动态 SQL、触发器和重载未做 PG 验证，**不能据此裁掉剩余四张，也不能把84当最小可执行闭包**。
保守正式化可先声明全88中除真正 F0 已拥有 Q01 外的87张新表及其完整附属对象；
若缩减则须另做精确例程签名/触发器/动态分派可达性与缺对象反例，不能沿用68张数字宣称执行完整。

## 3. 真正 F0 的角色、marker、history 与 M3 契约

### 3.1 不得自行制造 F/E 或 I

- `migrations/_migration_authority_provision.py:124` 的 `provision_migration_authority` 使用原迁移锁、持久 carrier 和同步写入的 owner-controlled 本地 anchor；不是预设字符串或事后 stamp。
- `_f0_alembic_admission.py:117` 的请求/实际头/history 准入和 `_f0_alembic_operation.py` 绑定同一物理根事务、可信 P、操作 UUID、已持久化尝试。
- `_f0_upgrade_ddl.py:88-94` 在第一条角色 DDL 前要求 F/E 均不存在；同一原升级创建两角色，NOLOGIN/NOINHERIT/NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION/NOBYPASSRLS，并写 marker `dayu.schema-authority/0010-created/v1`。仅手工 CREATE ROLE 加相同 COMMENT 不是来源证明。
- `_f0_install_authority.py:174-197,201` 在真实 Alembic 版本 CAS 和完整对象/角色目录验证后，同根追加 B/F/E/I。不得由 Q60 installer 插入替代 I、伪造 marker/anchor，或用诊断 bootstrap 创建同名角色抢占来源。
- `_migration_authority_roles.py:106-151` 读取全实例共享角色依赖；Q60 新函数归 F-owner 或新策略/ACL引用 F/E，都会改变依赖集合。新扩展契约要明确这些增量，不能只准许新表名。

### 3.2 真实0010与现有 M3 不兼容处必须显式处理

`human_session_migrations/env.py:31-51` 只接受 public0008，存在 carrier/anchor 时只接受 P/R，
不是“任意 F0 就绪头”。`catalog.py` 同样检查公共0008。
所以不能把真实0010悄装进去后声称 private0009 的既有契约未变。
即便第一次已在8上装了 M3，重复 init 仍会撞到新头/I前沿；
runtime/catalog 准入也须逐项核查，不只改单一 Alembic env 条件。

最小受控契约至少同时明确：
- 真正 F0 从8到0010的原版 ARC 增列/索引/回填、lease/ARC后继、父表安全变更是否属于获批集合；如“不得替换守卫”仍绝对适用，则本路线仍阻断。
- public head 真实变为0010，private head仍9；M3安装/重复准入怎样验证真实 I 与后继 Q60 extension receipts，不接受伪 I。
- 对原 F0 历史封存保持不可变；后继声明自身精确新增对象、角色依赖、安装前后像、实际版本与失败恢复。
- Q60 新对象可声明并集，但旧 Job/ARC 的列、策略或权限变化不能塞在“新增对象”条目里；须单独列明差量并验收。
- 单根事务要求需明确覆盖范围：F0既有 authority provision/持久尝试有跨事务和本地 anchor 协议，不能将其当普通 SQL 拼入 Q60根事务。Q60安装可以在真实已验收 F0前沿上独立原子提交；若要求8+9至全闭包一次总提交，必须重设计并验收 authority 协议，而非去掉原 COMMIT 或隐瞒持久前缀。

## 4. 诊断 parent-delta 与测试专用部分：精确排除

`../full88-native-original-schema-bootstrap-v2-parent-source-20261025/parent-delta.sql` 全文件不得作为正式资产执行；
原件摘要见附录。其块号不是批准执行顺序：

| 诊断块 | 内容 | 正式处理 |
| --- | --- | --- |
| parent001–002 | 父表锁、fresh-empty与候选列缺席断言 | 只可借鉴检查意图；由原 F0 准入/锁/数据前像接管，不以空库冒充真实回填 |
| parent003–005 | 原lease身份检查、CREATE OR REPLACE lease、替换后检查 | 全排除；只有获批的真正 F0 lease 后继能改变原守卫 |
| parent006–029 | 原父表权限/authority列/零行回填/NOT NULL/精确键/FK/CHECK/活动槽索引 | 不从诊断块搬运；逐项映射真正 F0 correlation schema/回填目录。此集合涉及原表，不能按“新增表”批准 |
| parent030 | 合成 ARC immutable guard 替换 | 排除；使用真正 F0 correlation guard 及严格身份核验 |
| parent031–033 | app mutation revoke、列权限 revoke、SELECT grant | 排除；保持真正 F0 已受控的父表安全/ACL，不复制诊断权限修补 |

其他必须排除或重新封存的来源：
- `bootstrap.sql` 整包及 M3夹具的 diagnostic suffix：含原schema/事务/parentdelta，不可正式执行；即使 suffix 摘要固定也不产生来源 authority。
- P1:1 的 F-owner CREATE ROLE；真正 F0角色已拥有原生来源。P1:2 `btree_gist` 是独立 extension 前提：原八迁移源未搜到安装它，必须明确获批安装/版本/对象集合，不能把 IF NOT EXISTS 当身份核验。
- P1 中 Q01 的全部26个块（含 CREATE、约束、owner/RLS/policy/ACL），不得覆盖真正 F0 Q01；其它表指向 Q01 的 FK保留。相同核心 DDL不等于可覆盖其原 OID/策略/ACL。
- original395 的文件头 BEGIN/CREATE E role/两个 schema USAGE grant 与尾 COMMIT 不可直接复用。需由正式 builder 按固定边界派生并单独 pin，角色/既有权限由原 F0核验。395函数主体无 lease/ARC守卫或 O01函数同名定义，但仍须检查新对象ACL与旧角色依赖。
- tests 中临时 `_fixture_*` definer桥及 `DROP _fixture_*` 清理不得进入正式包；`test_b0_shadow_fill_source_selection`、`shadow_buy_locked_capture`、`buy_admission_pre_e`、`buy_fill_pre_e` 等会创建桥，最终 public deployment 再删除。正式包只发布最终公开入口，不先授测试桥再删。
- `shadow_buy_locked_capture._install` 对 O44执行字符串 CREATE→CREATE OR REPLACE 转换；不能把这种测试转换当未声明的生产替换。声明原 O44与后继身份/迁移顺序并固定实际产出。
- 原发布 test 的 `verify_synthetic_session_ack` 被 M3夹具替换为仅收集 Q60目标；所以附录中的 `synthetic-brief-session.sql`、`synthetic-brief-session-read.sql`、`synthetic-brief-decisions.sql` 是静态可达的**排除项**，不是 M3安装依赖。
- `vectors.json`、F2 schema JSON、矩阵、API.json 是生成/核验输入，不能当 SQL执行。
- seeds 内嵌的 q010/q012/q013/qpop 和 sealed_outcome_views 真实 guards/views 属于有意义的生产依赖来源，但目前仅在测试目录；不能以 import tests 获得生产安装入口。应原字节纳管或固定派生来源，测试改走正式入口。
- `job-owner-access.sql` 不是可直接纳管的兼容补丁：真实 F0前置不符，且包含额外旧父表权限/策略，详见第1节。

## 5. 来源执行次序与需要纳管的生成器

以下按已有原生发布测试的调用源码追踪，不运行其数据库效果：
`m3_trusted_human_session_fixture.py` -> `brief_precedence_publication.test_native_precedence_publication_and_application_ack`
-> `common_outcome_publication._install_and_seed`。源码中事务分散且夹杂 seed；
正式实现必须将安装DDL与业务数据生成分离，不照抄多个 admin.begin。

| 阶段 | 直接来源与保留顺序 | 正式化检查 |
| --- | --- | --- |
| 0 | 原8+M3 + 真正F0受控前沿 | 先解决第3节，失败不得执行业务DDL |
| 1 | P1新表CREATE -> 约束/索引 -> owner/RLS/FORCE/policy/精确ACL | 全部原件块号/摘要已在结构来源；选择完整执行表集后重新固定，不改原父表和Q01 |
| 2 | 395主体；v6 001→007；正式 Job读取边界 | 395新例程依赖其复合类型；v6 007在提交前收紧临时 PUBLIC；禁止复制不兼容 job-owner-access |
| 3 | buy-source-population / post-lock-preflight / fill-config source→release→binding→publisher→request-hooks / source-approvals→tradability→market→selection | 这阶段只安正式依赖，不留测试桥；精确路径与摘要见候选表1–12 |
| 4 | O44后继 / economic-inputs / opening-funding / admission reserve→intent→checkpoint→treatment→ready / late-claim→owner-plan→fill-intent→locked-capture→PRE_E | PRE_E必须生成器与矩阵双pin；保留原ledger/calculation语义 |
| 5 | admission recipe 009片段 / reservation-hashes→ledger-plan→effect-carrier→rows→order→replay→child-manifest→checkpoint→write→deployment-pin | recipe只取冻结中间片段，不能执行全009临时安装分支 |
| 6 | fill economic→native-leaves→state-roots→PRE_E / O14→O15-obligation / T1-plan→ledger-plan→detached→native-transitions→child-manifest→write / combined→public-deployment | 保留原公开execute主体，正式入口而非fixture代理 |
| 7 | O15 request-codecs→confirmation / common-outcome-final→cut / cost知识guards / ineligible treatment→proposal→checkpoints→transition→unit-outcome | cost/knowledge目录owner/body/trigger逐项固定，不借由空seed绕开 |
| 8 | forward-missing→label→coverage→pairs / full34 threshold→semantic→confidence-policy→confidence / interval→empirical / rejected-loss→mark-grid→held / calendar→cash→portfolio→views→brief-outcome-items | 全部是Q53/Q60内容生成路径，不是只有CREATE TABLE |
| 9 | q010/q012/q013 / qpop guards（原seed中隐含DDL）；Q53/Q68政策数据随后走真实原writers，不直插封存证据 | 带原bytes纳管安装，生成测试seed与正式schema分离 |
| 10 | settlement-knowledge-cut / incident-genesis→incident-items / human-policy / pending-observation→pending-items / billing→assessment-claim→continuation→input-seal | 对无历史/零成本有显式head/guard依赖，不能因数据为空裁掉 |
| 11 | external-gate→pause-trace→bounded-pause / thresholds→eligible-evidence / Q84 source→publication / O45 ledger-safety+knowledge-incident guard/triggers / eligible-pause-v2→threshold-witness→threshold-pause / human-review-action | 防止弱V1中间入口在根事务外可见 |
| 12 | settlement-recovery-prefix→history-capacity→observation-clock→observation-items→P09-input-seal→recovery-metrics→aggregate→composed→precedence-evidence | Q68与Q69精确bytes、registry版本、所有读取器绑定必须核对 |
| 13 | p09-human-brief-incident-pause→bounded-brief-human-ack→published-brief-read→p09-precedence-publication | ACK owner已由M3合法创建时，只允许现有严格同属性角色接纳；不修复漂移，不增旧ACL |
| 14 | Q60/Q68/Q69真实writer业务效果 + M3 | 在正式schema上迁移43项E2E，保留原不变量，不使用diagnostic suffix |

上表是依赖偏序，不保证任意行内文件可任意交换。例如人类策略、零历史head和O45知识守卫在原fixture
可能安装在多段seed中，必须依实际函数body依赖重排并以真实PG验收，不能宣称此表已经“全新正式安装通过”。

### 可复用原生安装代码：语义复用，不搬 tests 到运行时

- 真正 F0：`_f0_alembic_operation` + `_f0_upgrade_ddl.apply_f0_upgrade_ddl` + `_f0_install_authority.write_f0_install_authority`；角色来源/列/守卫/Q01/原型writer要整条协议复用。
- `utils/install_preal_predecessors.install_preal_predecessors`：可参考原migration-lock、root-transaction、每步ACL读回、BaseException整根rollback模式；其九资产仅是部分前驱，模块已明确不含完整bootstrap，不能作为 Q60 installer。
- `utils/install_shadow_o20_recovery_staging.py` 及 profile installer：只借鉴pin/实际ACL/目标身份/根事务校验，不修改固定资产。
- `tests/integration/investment/admission_pre_e_native.py`：冻结矩阵→11原生row编码器，生成前精确列目录核验。需移至获批生产安装模块，固定生成器及每个产出。
- `admission_projection_recipe_coinstall.py`：固定原009的类型/函数片段、payload SHA、逐签名body与owner-only/前后目录检查。保留有效验证，不引入兼容facade。
- `buy_fill_key_native.py`：F2冻结matrix→复合行encoder；正式实现必须保留真实目录一致性核验，而非硬填字段。
- `test_b0_shadow_policy_full34._install`：从两个封存install源截取只读定义，核对126依赖+5候选+extractor；完整install.sql含metadata/其它安装阶段，不应整包执行。
- `native_model_cost_set.install_cost_set_guard`：复用真实原cost-provider/knowledge函数与trigger来源；不是以空cost测试的行数代替守卫安装。

## 6. 本地派生字节核验（无数据库）

固定边界派生的395函数主体（从第一个 `CREATE FUNCTION ` 到末尾 `COMMIT;` 之前）：
3433968字节，SHA256 `cbf2aa347d3e95a04d38e07468a8e69a6805557835e52a6efdc2729c00db11d1`。
这是供后续builder复核的候选派生身份，未写SQL文件、未执行。

full34/recipe片段与PRE_E产出均只在内存计算。full34起始分别为
`CREATE FUNCTION dayu_platform._rr_t_shadow_threshold_policy_body_v1`、
`CREATE FUNCTION dayu_platform._m1_new_policy_component_values_candidate_v1`，均到其后的 `DO $metadata_guard$` 之前；
recipe从 `CREATE TYPE dayu_fill_control.admission_recipe_rule_v1 AS` 到 `-- 精确 owner-only` 之前。

| 派生物 | 字节 | SHA256 |
| --- | ---: | --- |
| `full34-threshold` | 4297 | `3d5c5c1261c5c2194e0f3a286adff7cc55fd891b90573412886c6e8cd53b5853` |
| `full34-semantic` | 22983 | `2d3aef8fc120bb211aa9104d03b402d0f8fdebd4fe36271b0a9697a1ef37463c` |
| `admission-recipe` | 111070 | `ab47174b4bd37016c9b9d6c85808840e94b5c1e9be6c7b84ab1f208312a93463` |
| `pre-e:quant_policy_snapshots` | 4021 | `5c2b2a97870f775cb39e83780fe79d9125aed02376988849bef87b04c8553520` |
| `pre-e:shadow_portfolios` | 5023 | `c1d0affe3101332b1aa6532ff941f2e2758551ad05cd1e1cd12d5d2ef08d311e` |
| `pre-e:baseline_allocation_lines` | 6526 | `2c6c1231359cc6d31c9dab5e66e3087a2edbe1c08854f0cb20df8cfe347ed9c2` |
| `pre-e:trade_proposals` | 5527 | `615841dafa6fc127be4ba3d03933f604d3780899e13e24759115e6009560f3f8` |
| `pre-e:trade_proposal_lines` | 6152 | `7e04335b101b6982d394c3fb60d60e79745c0932d9666228d377f38cccde5e67` |
| `pre-e:risk_verdicts` | 6697 | `72ba1cf75cd92b9a3d5771e92d7e44c9adddb9c4a24be1092dd346474e9cef6e` |
| `pre-e:treatment_lines` | 8874 | `b10875e3d62a16ab4890a898eb1ca0710eba378a3f5c704cf84c2224e5c34b6e` |
| `pre-e:shadow_cash_accounts` | 7553 | `03cfad8f84459fb761a9fb074e5b87d1419b1cbbac1b9ffe8695e009410a7e19` |
| `pre-e:shadow_position_lots` | 9017 | `a0f1806d9e811806f306525a5adffc47fa7a555982ee0076afc1cb447a79f3fb` |
| `pre-e:shadow_reservations` | 10509 | `a90f6f84c7c24395a06a5074b982820e607f54fd410b493f3dea3ce84fc06314` |
| `pre-e:shadow_projection_receipts` | 8843 | `071515402d60ce6fef099cd63d4b8e318b329f60c65a8a7df2283a8831526c29` |

## 7. 调查时原件摘要：基础/真正F0/生成器

路径相对于本worktree；`../` 指同机既有封存归档，**正式包必须纳管其实际字节，不能依赖开发机邻目录**。
F0相关Python摘要只是本次读取身份，之后主线程受控变更应有自己的新封存。

| 原件 | 字节 | SHA256 |
| --- | ---: | --- |
| `../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql` | 3434331 | `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` |
| `docs/plans/shadow-execution-owner-20261114/job-owner-access.sql` | 4486 | `bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql` | 5813 | `fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/002_codecs.sql` | 4826 | `5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/003_auth.sql` | 5723 | `85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/004_requests.sql` | 7234 | `dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/005_execution.sql` | 12052 | `bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/006_finalizer.sql` | 6952 | `38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/007_grants.sql` | 9237 | `5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963` |
| `docs/plans/shadow-execution-owner-20261114/human-brief-eligible-pause.sql` | 34583 | `eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd` |
| `../full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql` | 1412633 | `e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac` |
| `../full88-native-original-schema-bootstrap-v2-parent-source-20261025/parent-delta.sql` | 19278 | `b019f7ec747cc80a72be4459c47e83ce924ad35489aec5d42963a084c1f6d173` |
| `../full88-native-original-schema-bootstrap-v2-parent-source-20261025/bootstrap.sql` | 1623814 | `9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6` |
| `dayu/investment/storage/migrations/f0_versions/0010_agent_run_outcomes.py` | 1010 | `157bb9756033af43e8debac0b73e24e700e36dbd739c989dc45df03f64f8b9ae` |
| `dayu/investment/storage/migrations/_f0_upgrade_ddl.py` | 5589 | `6773bcfeb626503839e384c14042156eee19fe2b03420d825a73536afcc3fc1f` |
| `dayu/investment/storage/migrations/_f0_correlation_schema.py` | 15285 | `9192a223f52775b7033cae39dc62da7596ae47304c0eab95dcfebfc84080a5aa` |
| `dayu/investment/storage/migrations/_f0_correlation_guard.py` | 6511 | `ddcbc504b78db1515a611929550bd0e3cc0e26748f5f08bc1e6fde69a16202ad` |
| `dayu/investment/storage/migrations/_f0_lease_release_guard.py` | 5820 | `ddaf477064286e18b4e58e9d28d4e2c07ab855b0e47cb8b44876bacc3d8eb640` |
| `dayu/investment/storage/migrations/_f0_outcome_schema.py` | 12453 | `3064c5d55a26b2e5e6e624fd9fba0fbbcf0831d966d70bc33bdc9860bc07d204` |
| `dayu/investment/storage/migrations/_f0_outcome_v1_sql.py` | 54262 | `1e5e69361492e2f4ef2b492c37f9bcf235a3366a1bbf738750c3fc267ecc2cbf` |
| `dayu/investment/storage/migrations/_f0_install_authority.py` | 12586 | `58095cfe2c31279218c58a30c9753787cbb36d80cdf899f05830618a97fdae3b` |
| `dayu/investment/storage/migrations/_migration_authority_provision.py` | 8728 | `03a727e8a3946e61f7d0e7816fff1f644edb442d62d1fa9f9ad3f4e7872b916f` |
| `dayu/investment/storage/migrations/_migration_authority_roles.py` | 12928 | `a9db919e9befb259c5be0bc505d442b3c938d1344b983b1af1b263e8fef27984` |
| `dayu/investment/storage/migrations/_f0_parent_security.py` | 17617 | `95f386fe903048c56b4487da5b47620d4547a7057e5000137bce573897326204` |
| `dayu/investment/storage/human_session_migrations/env.py` | 5911 | `f88d63e6c5a97dca6fb74b0c9d5946f3f301852fc1c344f53ccd561b2b9c1979` |
| `dayu/investment/storage/human_session_migrations/catalog.py` | 7475 | `6fee4a25451bc24f167c49c90dc1d6dbae23cc3f3eb91c18474b6d961d19f042` |
| `tests/integration/investment/admission_pre_e_native.py` | 8423 | `2e6a235c0bce130f2a847bd691a0d9acaeb5760c285cc3bf0baf078633cdc539` |
| `tests/integration/investment/admission_projection_recipe_coinstall.py` | 7088 | `2155156268dbde51dc8da23e7a22d0ba6d971b877cf608206954ef0e57dd12b9` |
| `tests/integration/investment/buy_fill_key_native.py` | 2775 | `23fa368983cfa22bc0b405f4610c9347f8ea55916a19caf0a805bbf07f6c0bfb` |
| `tests/integration/investment/test_b0_shadow_policy_full34.py` | 12209 | `7249626fcdd6aaf13166f87b37e8f1fabc3bbd2f1630bc427a761df5c2446088` |
| `tests/integration/investment/native_model_cost_set.py` | 10214 | `480ab4518563b996f39f43d1d85f3bffd5b57146be090e0b9e3a1f311a1d7112` |

## 8. 原生发布链的精确候选来源索引

静态遍历160个可达fixture/helper函数得到133份已核验原件，所有已声明pin匹配；
另一个未能由静态表达式解析的eligible successor已直接读源确认并在基础表补齐。
编号是首次静态遇到顺序，**不是可执行安装顺序**；包含测试oracle和第4节排除项，不能直接for-loop执行。
该索引避免漏掉原seed内安装的guard，但没有把动态生成/目录查询伪称成已封闭的生产执行图。

| 索引 | 原件 | 字节 | SHA256 |
| --- | --- | ---: | --- |
| 1 | `docs/plans/shadow-execution-owner-20261114/buy-source-population.sql` | 5960 | `ac83c161c6ff94ef7d3101204e793321bb3c584eab34aa6f741bbcdbecc584e8` |
| 2 | `docs/plans/shadow-execution-owner-20261114/post-lock-buy-preflight.sql` | 7696 | `4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d` |
| 3 | `docs/plans/shadow-execution-owner-20261114/buy-market-reference.sql` | 9369 | `0b0540dd838a6921e0bb7ef0d4fce8681790ac799b23286bfb022eed57af29dc` |
| 4 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-source.sql` | 10260 | `2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485` |
| 5 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-release.sql` | 4732 | `b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3` |
| 6 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-binding.sql` | 23237 | `0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1` |
| 7 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-publisher.sql` | 19196 | `e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c` |
| 8 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-request-hooks.sql` | 6649 | `3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52` |
| 9 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-source-approvals.sql` | 5578 | `969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd` |
| 10 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-tradability-source.sql` | 16725 | `6311a1d228faddd24778780a6618a5980334f3d2a4a3e1c54084bebf6b7781ac` |
| 11 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-market-source.sql` | 11459 | `d187502c0f168619e60d4185d38149612722bda187d3bb6d7b01250d64a3b235` |
| 12 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-source-selection.sql` | 9634 | `a2609c282e529d7b989a2a417d4cba69a9d1edfe407ddfa18af5c980b749f67f` |
| 13 | `docs/plans/o44-replay-successor-20261114/06-O44-complete-proposed.sql` | 31026 | `1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b` |
| 14 | `docs/plans/shadow-execution-owner-20261114/buy-claim-economic-inputs.sql` | 7776 | `a543703d43f5334e9cfd28af36e875ec66da7924662d8446788dbd62d0276f71` |
| 15 | `docs/plans/shadow-execution-owner-20261114/buy-opening-funding-preflight.sql` | 17848 | `267f291bbb87bc3553c088001f96083aafd58f3ab1f7f6402813ca655aae460f` |
| 16 | `docs/plans/shadow-execution-owner-20261114/buy-admission-reserve-plan.sql` | 6973 | `b8235e58c43829053373c8b368a9880d1085d6858530e6c13468521a5c47232f` |
| 17 | `docs/plans/shadow-execution-owner-20261114/buy-admission-intent.sql` | 13549 | `3688112f3435f2b0bb271385a04cea3aed4eedfa31b0bc0e2f498e2c42ffeb59` |
| 18 | `docs/plans/shadow-execution-owner-20261114/buy-admission-checkpoint-before.sql` | 7341 | `15197899972ac7a3e4166310e00d0973b31b2edf8ab3fa57c16e734debbf04d3` |
| 19 | `docs/plans/shadow-execution-owner-20261114/buy-checkpoint-treatment.sql` | 13292 | `ac074271a37c0e5cddae96bb21a6c210bf54330e5b124bb84abb50037d6a3ee0` |
| 20 | `docs/plans/shadow-execution-owner-20261114/buy-admission-checkpoint-proposal-ready.sql` | 5078 | `c9844749154cd4aa98904be9bd0161354be75bcefbfffd4f4c722eb88035eef0` |
| 21 | `docs/plans/shadow-execution-owner-20261114/shadow-execution-late-claim.sql` | 8479 | `8eafe607e420617552c5ac29aa2b8c4105758af837cce7b5043e71474b86686d` |
| 22 | `docs/plans/shadow-execution-owner-20261114/buy-admission-owner-plan.sql` | 8382 | `83ed50242b7eaaa477ff8c3396a9f4194398eced63eaf63563669405976ec3e9` |
| 23 | `docs/plans/shadow-execution-owner-20261114/shadow-fill-intent.sql` | 20591 | `aeb66654bad25e6c8e2f49b4e4e4be7a287fb20337c4fd7b713af7d5d3a09424` |
| 24 | `docs/plans/shadow-execution-owner-20261114/buy-admission-locked-capture.sql` | 6487 | `2ab4bd4da2ce344791da4e0583c0c9fb78388c5d112c19cc563dfeecc1204260` |
| 25 | `../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json` | 72825 | `6bb84faef47a4eb1be0d30af0fea4e3821e507a1042cd6882ff0918f257587ce` |
| 26 | `docs/plans/shadow-execution-owner-20261114/buy-admission-pre-e.sql` | 15698 | `649de2dbcac306e0838b18d7d525b982e3788087e0d20837d15a1ae408cb9cfa` |
| 27 | `../full88-ADMISSION-recipe-Root-native-runner-v18-stage-20261029/proposed/009_admission_projection_recipe.sql` | 113586 | `3da889ddc6c14bb058cbaec472c66738254ce20b8dab74309f6f4cb749297757` |
| 28 | `docs/plans/shadow-execution-owner-20261114/buy-admission-reservation-hashes.sql` | 13454 | `201e6dcacd137481b037d79510c50d9c5f19c8e5c0c6e2d91f19ca8d1669b09d` |
| 29 | `docs/plans/shadow-execution-owner-20261114/buy-admission-ledger-plan.sql` | 6723 | `9b2f40fe8184fbd7596e9a50765f2c5c8f5ee3da8f1ffa2e47755b8a0f35a99e` |
| 30 | `docs/plans/shadow-execution-owner-20261114/buy-admission-effect-carrier.sql` | 27175 | `b4ba8fee26fd2597aa955b897c7bcc359918a1108c2aaede9af130a39330dd2d` |
| 31 | `docs/plans/shadow-execution-owner-20261114/buy-admission-reservation-rows.sql` | 56292 | `64361ae74810a2a9d97193217604f3c9b4e36e31d43c7d2a36d5342b3e9c7319` |
| 32 | `docs/plans/shadow-execution-owner-20261114/buy-admission-order.sql` | 23668 | `713a564b58a3bb3546a2f28c54ea7e25d24297673d6b36020a59b1b7dd0ced4d` |
| 33 | `docs/plans/shadow-execution-owner-20261114/buy-admission-replay.sql` | 16154 | `9b37e14dd0c70d9edc4952dafe9290b241b58ef8342b670aba69e1f45040c889` |
| 34 | `docs/plans/shadow-execution-owner-20261114/buy-admission-child-manifest.sql` | 6329 | `130cd97434bcef68c51dacd995ad6aeccbb4fd2ed522fc80c71a40425c394f7a` |
| 35 | `docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql` | 2651 | `97a01fb08bb3dd35f5040076d3ec3dee42f13f7a43d150e42ddbf6069ff7dd66` |
| 36 | `docs/plans/shadow-execution-owner-20261114/buy-admission-write.sql` | 25361 | `b05f65fab44875db27f488c14fe8231de4ed9365c2539725a0e4a5f1d22e07f7` |
| 37 | `../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json` | 66526 | `f07e92a7798f137e953ec340f89b4f69d23703f2e8b6654a742f352c7362a5cb` |
| 38 | `docs/plans/shadow-execution-owner-20261114/buy-admission-deployment-pin.sql` | 30329 | `84ea0b25daab6db4bf05d8265f828cd100f37b6ae7bc5e5dbef40d1b9f780d27` |
| 39 | `docs/plans/shadow-execution-owner-20261114/buy-fill-economic-source.sql` | 22535 | `bf5be3d62075bada12803aff88370aeafd27665c8d35ed61e0609aa2c6f3ee26` |
| 40 | `docs/plans/shadow-execution-owner-20261114/buy-fill-native-leaves.sql` | 14076 | `1fe482a8d00f32428749dbab0d197b86917418dc0cf514c02ff2d62e66c99146` |
| 41 | `docs/plans/shadow-execution-owner-20261114/buy-fill-state-roots.sql` | 24803 | `59a76662b9a4886522879ebff902bde5456edb33c50eb48a60bcf2a131941247` |
| 42 | `docs/plans/shadow-execution-owner-20261114/buy-fill-pre-e.sql` | 9030 | `cb45a143a5981358aff25159b71f2e49106ab46c7d319e54548f9c81f83a12ae` |
| 43 | `docs/plans/shadow-execution-owner-20261114/staged-o14-buy-t1-parent.sql` | 16953 | `b6ebc6097e17586dcc0d8644077f1f6de2979531d790a1fbd574400d3b98350b` |
| 44 | `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql` | 18701 | `27489b14d093fcb3b4e5b7ee8bb487312927c8ecc560c2f5ba35b3d666f97482` |
| 45 | `docs/plans/shadow-execution-owner-20261114/buy-fill-t1-plan.sql` | 26235 | `a83800229893086a2941f59d9424f9f09effa59492241d5cc6abdd886fe317f2` |
| 46 | `docs/plans/shadow-execution-owner-20261114/buy-fill-ledger-plan.sql` | 19165 | `1bd89cbe54649684ef63ca333bd8fd56edbb6bc5c4a8f2e75edce330a677201e` |
| 47 | `docs/plans/shadow-execution-owner-20261114/buy-fill-t1-detached.sql` | 14902 | `4f240f251ba43a3ae1bcfc7a52030d3ecc8d8f8e86bd9fc24a7a609303bde2f3` |
| 48 | `docs/plans/shadow-execution-owner-20261114/buy-fill-native-transitions.sql` | 31460 | `fcac29c1bd5d35416f1235eb3790793959349cb93ce83a00d64a7c59fea1b025` |
| 49 | `docs/plans/shadow-execution-owner-20261114/buy-fill-child-manifest.sql` | 10124 | `7bddf01500bc7b6256ad6d6237693d6e5ee59f3b389143d2a478c1e85a124d9d` |
| 50 | `docs/plans/shadow-execution-owner-20261114/buy-fill-write.sql` | 27735 | `d055665c37cfbfdf7c2cb1ec1befd0b79a076d512050d2e57d4479b8601771ab` |
| 51 | `docs/plans/shadow-execution-owner-20261114/buy-admission-fill-combined.sql` | 6788 | `e0acef1b2d36ca1e9208ca9fc447e9deedeac03eb8b710dc7bf90fea8d982d5c` |
| 52 | `docs/plans/shadow-execution-owner-20261114/buy-combined-deployment-pin.sql` | 78601 | `e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989` |
| 53 | `docs/plans/shadow-execution-owner-20261114/staged-o15-q77-request-codecs.sql` | 8752 | `73c19363ab22d8714298f2ef32031e1eee76b40c27233b67983a64fff5ae29dd` |
| 54 | `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-confirmation.sql` | 33210 | `4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6` |
| 55 | `docs/plans/shadow-execution-owner-20261114/common-outcome-final.sql` | 49482 | `9db2994c871581582a55a367539e4cd877dbd603d5246230dd30562e805fe7ef` |
| 56 | `docs/plans/shadow-execution-owner-20261114/common-outcome-cut.sql` | 31303 | `f36e0c5c5a61e1cb461064cc7435cc8ba03c0a1748f50fbca3780defb63b6cb0` |
| 57 | `../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-functions.sql` | 139767 | `7ea697e68bf0316097ea0bd81d6ae13f310878233cee766a03289a7091e3f427` |
| 58 | `../full88-cost-provider-two-family-literal-completion-20261024/minimum-private-acl.sql` | 13167 | `fbf5183323ead7108dd91e13eb6e8723149a6b07ed2e2a81081e0867a33ed23d` |
| 59 | `../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-triggers.sql` | 896 | `697d73e69deea2b58233f94d95b17eaa0ccc9dec5a78af340ddac949ab44f1a5` |
| 60 | `../full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql` | 178803 | `a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171` |
| 61 | `docs/plans/shadow-execution-owner-20261114/ineligible-treatment-lines.sql` | 14892 | `84d607500a08e04becfb27debcd3b7c0c56dad9853518279b8cbc2e86830d45f` |
| 62 | `docs/plans/shadow-execution-owner-20261114/ineligible-proposal-finalization.sql` | 42081 | `12c5ca9339e52b652372558b13f02cac58bf9d8a4ab209466bdeee08a80ab1f3` |
| 63 | `docs/plans/shadow-execution-owner-20261114/ineligible-checkpoints.sql` | 12840 | `4f9c8d8d31d677cae08e5e275c7710c7841469f9194a9e5f057ceab7ac7c4c70` |
| 64 | `docs/plans/shadow-execution-owner-20261114/ineligible-unit-transitions.sql` | 16056 | `3b538a60d22842def8387930651a44ec93834bf7f7f89769c45fe5d1912bafab` |
| 65 | `docs/plans/shadow-execution-owner-20261114/unit-outcome-ineligible.sql` | 15743 | `2163366c89dc9b3b641f2e8c4b7f6f02c5a7a00944f4b33d78e924cae96dbfb8` |
| 66 | `docs/plans/shadow-execution-owner-20261114/common-forward-return-missing.sql` | 27143 | `7100bd993bebd8ccce762215ccd04071d1169de3afed2981a51517ed18460ec3` |
| 67 | `docs/plans/shadow-execution-owner-20261114/assessment-correctness-label.sql` | 16164 | `aa96fd9a5b5d5bd05005b329a311e1f83b7a3ae1f1cd67f10a5270e5079d0cea` |
| 68 | `docs/plans/shadow-execution-owner-20261114/common-outcome-coverage.sql` | 19547 | `5a7d41cb71b7613e8b398701641af43e905185b6c7d36573fc43d951eed40924` |
| 69 | `docs/plans/shadow-execution-owner-20261114/common-outcome-pairs.sql` | 13929 | `d92603150b92ae8cb8d6a1c891253fa39837ec67b24e211d06e6c73c4a0e6570` |
| 70 | `../full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027/install.sql` | 990375 | `4df6a36642489401f19cb50841a4422c3e8c060e867d2660ea9f48062a84dd92` |
| 71 | `../full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027/install.sql` | 1028941 | `026d84a0715830c1d8a59e06ad0ca3b52645852489d58e9f28adaf61c1e36ab9` |
| 72 | `../full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027/API.json` | 27283 | `42cd92cc877b483362d13537fd31ef4a639ebf0f1a5a698209ad8d159a1ff464` |
| 73 | `docs/plans/shadow-execution-owner-20261114/calibration-confidence-policy.sql` | 15331 | `1ff7526033df5808d22b966f26144b7cefb2033730bcb31944cded98ba09e52f` |
| 74 | `docs/plans/shadow-execution-owner-20261114/common-outcome-confidence.sql` | 17123 | `a174d5615274fb9c6af2fcc16495b61e5aeefeeede21f439bc170be01321706f` |
| 75 | `docs/plans/shadow-execution-owner-20261114/calibration-interval-policy.sql` | 15266 | `165967585761d22f6a5df495855288e7e58a604db519950e12acbf10f511f21e` |
| 76 | `docs/plans/shadow-execution-owner-20261114/common-outcome-empirical.sql` | 17028 | `efef78d12ea889543432f30dbda678652ad06517bdb79ae6300111f2b992e6ab` |
| 77 | `docs/plans/shadow-execution-owner-20261114/common-outcome-reject-avoided-loss.sql` | 22016 | `e2d60237e10f4801f62a2b98afc8859bf7a5cf9812d31f5f93f062576af9fa12` |
| 78 | `docs/plans/shadow-execution-owner-20261114/common-outcome-mark-grid.sql` | 27454 | `52144ac17db289a81e36aba36165076ceeaa5343ee7e31880c087197d2e375c8` |
| 79 | `docs/plans/shadow-execution-owner-20261114/common-outcome-held-valuation.sql` | 35624 | `4c6d39a084b21729e9a0e71f05bc2d80ae08392addfdcd61e18d062fb88c1f99` |
| 80 | `docs/plans/shadow-execution-owner-20261114/common-outcome-calendar-grid.sql` | 22030 | `1c471a23740be8fa273fa62899e31bffddf5a7cccba82c01b18e0398e444394e` |
| 81 | `docs/plans/shadow-execution-owner-20261114/common-outcome-cash-valuation.sql` | 13720 | `e9855837bcf0f1dd60c3c480366a13721da4dcdd5ffd7d63aa0667523638dec9` |
| 82 | `docs/plans/shadow-execution-owner-20261114/portfolio-outcome-arm-cost.sql` | 11782 | `1798544a124e1ba014782b8792fc7bfb20b67e6482ae4500c444bb82e6948803` |
| 83 | `docs/plans/shadow-execution-owner-20261114/portfolio-outcome-cash.sql` | 8463 | `e5f1470ea663a1c4489f3ae211d137a2575a33fa8f69829fde1ab270597e9556` |
| 84 | `docs/plans/shadow-execution-owner-20261114/portfolio-outcome-held.sql` | 32579 | `8e9ca398a52905bb07c86b1e64bc6f3b54ef23aec5290e6e7054d4dca5930ee8` |
| 85 | `docs/plans/shadow-execution-owner-20261114/common-outcome-portfolio-verification.sql` | 6770 | `55044cc2cd83e9c1bdc54166d889bcc921f597adaf544118f7d8df5e670b7b52` |
| 86 | `tests/integration/investment/fixtures/sealed_outcome_views/views.sql` | 10402 | `f49ac88270f0f8cb895cfea2345e95a1b76097a0b83a486371277eb2e22044c5` |
| 87 | `tests/integration/investment/fixtures/sealed_outcome_views/view-acl.sql` | 2449 | `1250e0db1c1311c17fbb9d9fa3c9cc2d09593d48457c27b5af9c2a8851d566c8` |
| 88 | `docs/plans/shadow-execution-owner-20261114/human-brief-outcome-items.sql` | 12549 | `1ce777da8adf66a1526309756d45f4f32d462be5191eb0c9877b83fa67f39cb5` |
| 89 | `tests/integration/investment/fixtures/q10_q12_storage/q010_storage.sql` | 4191 | `aa50acb9d1c36fa78dc4b6e355fe2f64c639ab8e0704abf54fba9e6e6e1a0c21` |
| 90 | `tests/integration/investment/fixtures/q10_q12_storage/q012_storage.sql` | 6222 | `48a4add0ad87b9f12f11360818db804ff13493cc674a187d08f1cedf8a78d8e7` |
| 91 | `tests/integration/investment/fixtures/q13_storage/q013_storage.sql` | 7722 | `5288537748d51fb3d0994897f9ac42106b400dbd2cec300f53fa0a58db224d4b` |
| 92 | `tests/integration/investment/fixtures/qpop/functions.sql` | 30555 | `d66d8080211806c321a34e3203759770b9eb7ccbfa24c8e841924b4a7292eeb7` |
| 93 | `tests/integration/investment/fixtures/qpop/install.sql` | 5202 | `bff7c9af16d79739b70906c1f8587e23a08a3ac16664b3ff30cd590ab9b42108` |
| 94 | `../full88-M1-NEW-policy-semantic-full34-match-fixtures-v2-stage-20261027/vectors.json` | 396988 | `f2f4c163ed32fc5be37f457eb68cb3022d701ea3c8a8b6a33a2a0f5da1e38d3f` |
| 95 | `docs/plans/shadow-execution-owner-20261114/brief-settlement-knowledge-cut.sql` | 14062 | `1f912e3867812bf123404df73096cc36b582945401ff6a0aa66497cab59e8aae` |
| 96 | `docs/plans/shadow-execution-owner-20261114/human-brief-incident-genesis.sql` | 10158 | `7c157ef51440dc18b4d0e57847d1d4c51ea71b68a257bdbc17bc1d1425573f0b` |
| 97 | `docs/plans/shadow-execution-owner-20261114/human-brief-incident-items.sql` | 38482 | `9b8d27e7c82cbb32f760c3c5e4ec241643d14c751c5fc99f8dc33a9c1648f4ef` |
| 98 | `docs/plans/shadow-execution-owner-20261114/human-brief-policy.sql` | 5383 | `e628b1e063a007fd0ac5d7e4a8b4fa5f5dd016773a71597b380a185386881166` |
| 99 | `docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql` | 18354 | `85752ca8fd198008311f0f42661f28ddbb05b0a4468de3109ad8f0eab5d6a485` |
| 100 | `docs/plans/shadow-execution-owner-20261114/human-brief-pending-items.sql` | 11903 | `d1ea7479adbed90bbbbcd7f92dab2ae43d3eafd196aba319d324633b903682f3` |
| 101 | `docs/plans/shadow-execution-owner-20261114/human-brief-billing-items.sql` | 17191 | `8c21cef0f1c613bd8e9ee1a315cd3d15b661a48bcc38a2a9f75fdfbe95dd26b1` |
| 102 | `docs/plans/shadow-execution-owner-20261114/human-brief-assessment-claim-items.sql` | 15704 | `f006deebffc734b7e936e3effd6939cb45e68958559c9f2c8a6807260eae6a34` |
| 103 | `docs/plans/shadow-execution-owner-20261114/human-brief-continuation-items.sql` | 30656 | `c02095b084eb321891b5f5db6fa29ad5efa88c386043f43b09d22706edd468d0` |
| 104 | `docs/plans/shadow-execution-owner-20261114/human-brief-input-seal.sql` | 30647 | `2b1898ef0a69dfbe5b9c90f7d798c30b00b88e0c4a8244ea45684c2f98d5606d` |
| 105 | `docs/plans/shadow-execution-owner-20261114/human-brief-external-gate.sql` | 14446 | `70238832260554c74042bfa93181ced7b46f7e1c8987d6db3a4b71b927580d31` |
| 106 | `docs/plans/shadow-execution-owner-20261114/human-brief-pause-trace.sql` | 12949 | `a46f0bea3f4a39e7e77b6245258328cb71187798939d0c4d9a22d700c14f6a42` |
| 107 | `docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql` | 22117 | `aec1a7c84ba4568862952019d5a166a70e341a6571f74a16ad18231db5acfb31` |
| 108 | `docs/plans/shadow-execution-owner-20261114/human-brief-thresholds.sql` | 6391 | `f0c76831ee862c39fb68b8b92248becdc83c3473ac2b6898b74357cf4caf2e3d` |
| 109 | `docs/plans/shadow-execution-owner-20261114/human-brief-eligible-evidence.sql` | 31855 | `f29c50bffe0f6833a54da86044e4ce958a4ddc92b09aa654b371df003308ad5d` |
| 110 | `docs/plans/shadow-execution-owner-20261114/ledger-integrity-t1-source.sql` | 14198 | `28d5bb8f69464f030ff75dee4c5522764e995b33d1b9dced2f911bf6449b3238` |
| 111 | `docs/plans/shadow-execution-owner-20261114/ledger-integrity-t1-publication.sql` | 14706 | `2946b84aea9a5f7fdb2e77062ba71f63b84805992f9cf218f2671f92354153f7` |
| 112 | `docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql` | 22622 | `32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5` |
| 113 | `../full88-knowledge-SQL-performance-and-install-fix-20261024/guard_incident_knowledge_exact_one_v1.sql` | 25811 | `edba0563cef706798c3aa9ebf072e880c8873613868268cc0f7f2997ba32947d` |
| 114 | `../full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-triggers.sql` | 1728 | `ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10` |
| 115 | `docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause-witness.sql` | 14370 | `f05c2031effb0b8fbb5b77bea73e3c7c14baa88f182a2f4af9eb55e24125bb68` |
| 116 | `docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause.sql` | 31193 | `4b77dc8dd7ce22667f55d58b6f94d5c2079283cae1c63246897e0b9f7e167889` |
| 117 | `docs/plans/shadow-execution-owner-20261114/human-review-action.sql` | 10624 | `dc00df06182efdb767cd6b145a29d055a8f0ae7b1381a26a8b0819ff52d860e7` |
| 118 | `docs/plans/shadow-execution-owner-20261114/brief-settlement-recovery-prefix.sql` | 9833 | `39a3424237993725d3a98db57d42ef315ab617d0d586a7d420cc06e2e2830c82` |
| 119 | `docs/plans/shadow-execution-owner-20261114/p09-history-capacity.sql` | 20064 | `f2a796a0c9a3b695d2f1df8c89bc3e3f3bd9314f34b665a11a48f02ccd9a5a65` |
| 120 | `docs/plans/shadow-execution-owner-20261114/p09-o42-observation-clock.sql` | 10742 | `ffb85a23dda080856c66bcab96f6baf0676f15ff38050a52903e6e058ccf02d4` |
| 121 | `docs/plans/shadow-execution-owner-20261114/human-brief-observation-items.sql` | 8869 | `10c3911eb67c737f6b4185f669195ad16c68c3e3f070a33b4ad53e7de05af245` |
| 122 | `docs/plans/shadow-execution-owner-20261114/p09-o42-brief-input-seal.sql` | 23121 | `956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2` |
| 123 | `docs/plans/shadow-execution-owner-20261114/p09-brief-recovery-metrics.sql` | 15824 | `164784f161000d55df9ca6fe9c44d2de8d4d155cf8b441c422558879f5398a0f` |
| 124 | `docs/plans/shadow-execution-owner-20261114/p09-brief-aggregate-thresholds.sql` | 16974 | `63ae3d5e464c1cc1140a2c8dba28b2ef3565281b390c27ded182fba0b765b33c` |
| 125 | `docs/plans/shadow-execution-owner-20261114/p09-brief-composed-thresholds.sql` | 3323 | `c39f39bcaad75ad65da25a50dab681a3af93860b0f749e357d2bb27ccddfbefa` |
| 126 | `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-evidence.sql` | 10100 | `a5efd70c9af25494dabff1dea07cc683306dcea602164c3660275ad897644ddf` |
| 127 | `docs/plans/shadow-execution-owner-20261114/p09-human-brief-incident-pause.sql` | 50178 | `505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b` |
| 128 | `docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql` | 11569 | `c7b510e5a48e8efb9ad4b727ba78de7df68d621f2e8508f9f21c255b47d300fe` |
| 129 | `docs/plans/shadow-execution-owner-20261114/published-brief-read.sql` | 4682 | `ee04388aba05ff1cb1f544fd2a6dc3921cfc02b2d786a722f27bd6a751815c9f` |
| 130 | `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql` | 41331 | `018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3` |
| 131 | `docs/plans/shadow-execution-owner-20261114/synthetic-brief-session.sql` | 17289 | `8f1205ca5b6d94dbe26c92ce1f874f307a3ffa4b513013b1852b5dfe38c388ed` |
| 132 | `docs/plans/shadow-execution-owner-20261114/synthetic-brief-session-read.sql` | 3661 | `b6ddd2a3360e35d211964c6f88d60750a7d6efa5a6efff801be68cd64a1a5e06` |
| 133 | `docs/plans/shadow-execution-owner-20261114/synthetic-brief-decisions.sql` | 12605 | `5ca60289fd0da13fa9eb22318a418d2d817e07f0d7debdf05b3a6913581a6b28` |

## 9. 最小落地序列与明确未完成项

1. 先落明确的受控契约，不是目录过滤：确定原版F0受控ARC/lease/parent-security变更、真实head0010与M3接纳、
角色marker/history来源、旧Job读取权限兼容方案。任一未定不开始业务DDL。
2. 经真正F0安装协议建立真实Q01/ARC/F/E/I前沿，或者由owner批准另一套等价但显式的新治理方案；
不执行parent-delta，不提前建同名F/E，不伪I、不stamp。原8+9是起点，不是已经拥有F0实例。
3. 选择完整表/例程闭包；优先保守纳管完整原件再审查裁剪。每个最终片段、动态编码器、最终ACL和writer
都做独立摘要与来源映射，排除测试桥、synthetic会话和诊断权限补丁。扩展/新role也须列入精确对象集合。
4. Q60独立安装插件仅在真实前沿校验通过后持原migration lock开启单根事务，创建新对象、验证实际owner/RLS/FORCE/
ALWAYS/签名/body/ACL/角色依赖，写自身receipt；任何SQL或Python验证异常整根rollback。
重复安装只核验同一封存与实际目录，不做CREATE OR REPLACE自愈。
5. 真正执行三项安装验收（干净、精确重放、中段失败）后，才将43项原生E2E换到正式安装路径，
保留144原表/3交易表零写、43证据表与原writers字节不变断言，并覆盖M3在9与F0后继组合的重复init。

**当前新增明确阻断**：原ARC必要扩展与禁止守卫替换的授权冲突；真实0010/M3头及I前沿契约冲突；
旧v6 Job ACL/策略前置与真实F0不兼容；结构68表不是运行闭包；生成器/片段和测试专用桥尚未形成完整生产资产包。
其中前两项不是新增schema/table/function声明能解除的；后一组需要正式化工作与真实PG证据，不能用静态hash或既有诊断测试数字替代。

本片实际执行仅源码/字节读取、AST静态遍历、纯派生与SHA256计算；没有运行PG、没有重跑长tests。

