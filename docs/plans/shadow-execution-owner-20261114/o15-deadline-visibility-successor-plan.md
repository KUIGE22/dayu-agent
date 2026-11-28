# O15 截止观察 F0 共装后继与 B5 成本双签名验收计划

## 冻结与故障定位

- 隔离树 `B0-B5-PgFixture-worktree-20261118` 的 HEAD 为 `8da6a59feee0a48bd2f41d98cf86b205cc584287`。`tests/README.md`、`tests/integration/investment/synthetic_brief_session_fixture.py`、`tests/integration/investment/test_b0_p09_successive_cost_evaluations.py` 有控制方进行中的改动。实施前核对工作树状态及这三份文件的 SHA-256，由控制方接续既有改动。
- 原始 B5 收据 SHA-256 为 `6d2e4e046849f8b0cc7ac724dd232d3536f9c030694744ba2fc0a4827be2e1e0`，结果 `1 failed, 2 passed`。双评估封存后，到期提交经 witness 调用 `observe_settlement_deadline_v1`，抛出 `55000 SETTLEMENT_DEADLINE_VISIBILITY_UNAVAILABLE`，双简报签名与恢复均未执行。见 `b5-successive-cost-decisions-8w6oemwq/pytest.log` 第 21、31、51、65、78 行。控制方另以同一共装路径复现了原 O15 正向观察测试的同一拒绝。
- 控制方在隔离 PostgreSQL 中以实际 definer 和 `search_path=pg_catalog,pg_temp` 取证。F0 实际装配收据 `b5-o15-f0-deadline-observed-policy.json` SHA-256 为 `8dd13c67792829e53e27271ecfa2fd355b0ab6b133c61c4434bb9ea8dfc955a8`。F0 之前装配收据 `b5-o15-coinstalled-deadline-observed-policy.json` SHA-256 为 `ed2caddb5398bf5ab905cedf592078cf925851ded4bcad65b3a5f80bad4ca9c5`。

## 唯一允许的运行目录

后继的完整目录集合按策略名的 C 排序如下。角色按 OID 集合比对，`WITH CHECK` 按实际 `pg_get_expr` 比对。

| 策略名、命令、permissive、USING SHA-256 | 直接角色 | WITH CHECK |
| --- | --- | --- |
| `shadow_execution_owner_read/r/true/f6b35950e8547a1c6952454403b5abd7f40ddae9749aff4ae4256d8a4e62021a` | `dayu_platform_function_owner` | NULL |
| `staged_o15_attempt_scope_v1/*/false/4bf7a4bd2d2927884983f953021870450539bdda7a91d5ad107a0ebb5e531682` | `dayu_platform_function_owner` | `false` |
| `tenant_isolation/*/true/ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036` | `dayu_platform_app`、`dayu_platform_function_owner` | 显式表达式等于原 USING，SHA-256 `ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036` |

原观察器与原 `_PIN` 保留供已冻结历史部署和证据复现。其三行目录的restrictive USING 摘要为 `64ab4bfbaddc27c90cbdfc6c5462b0905babc874293f862833af67b2c15b4c23`。新后继只接受上表。F0 独立 dispatch 的 `44c7a8dcd1458b12a50b6f14009365d0c34899dded6a1a5fee4d75f32d5a5ded`、F0 前两行式和原 `64ab…` 三行式在后继均失败关闭。

控制方在隔离 PostgreSQL 对同一条同租户合成模拟 attempt 复用了受限 owner 的写边界试验。两个 F0 profile 均成功取得 `SELECT FOR UPDATE`，独立 F0 的版本更新影响一行，共装 F0 返回 `42501`。两次均回滚，且从独立连接读回的原版本一致，资源清理前后相等。证据 `b5-o15-f0-deadline-owner-write-boundary.json` SHA-256 为 `b36460490f4ba52fc95abea7980bd9ba2a64dadc54a802191376ac89f9e7ead6`。`_f0_parent_security._OWNER_GRANTS` 授予 owner 对 Job、attempt、lease 的 `UPDATE(version)`。独立 F0 的同租户 permissive ALL 可与原 permissive UPDATE 的 `WITH CHECK (false)` 取 OR，独立 dispatch 的 restrictive `WITH CHECK` 为空并继承 USING。F0 独立 profile 的写边界另行跟踪，本次 B5 后继只准入共装。

## 可见性与写边界

1. `job-owner-access.sql` 首先要求 owner 无角色隶属关系及 `BYPASSRLS`。基础 `tenant_isolation` 仅授予 app。`_install_lanes` 后续调用 `install_fixture_research_routines`，其中 `_f0_parent_security._POLICY_DDL` 将同租户 `tenant_isolation` 装为 app 与 owner 适用的 permissive ALL。两条 permissive 策略均要求当前租户，O15 restrictive 进一步固定 `(tenant_id,job_run_id)` 与 `(tenant_id,definition_id)`。
2. 独立 dispatch 的 restrictive 条件允许模拟任务，或同时满足 `SHADOW_T1_SETTLEMENT`、`investment.shadow-settlement-continuation` 版本 1、同租户同 Job 同 definition 的第 0 代 `CONFIRMED` Q21，以及完全匹配回执标识与摘要的 Q77。只有确认且缺少 dispatch 时，restrictive 仍只允许模拟。
3. `staged-o15-research-owner-coinstall.sql` SHA-256 `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa`。该源先核对 restrictive 的直接角色、ALL、FORCE RLS、原 USING 摘要和空 `WITH CHECK`，随后把 USING 扩为 `(原 USING) OR EXISTS (同租户同 Job 的研究描述符)`。研究分支只允许 `fixture_research_primary` 和 `investment.shadow.research.continue.v1`，各自绑定精确 schema、版本、重试阈值和租约时长。同一 Job 的 definition 类型唯一，两个研究类型与 `SHADOW_T1_SETTLEMENT` 互斥，新增 definition 读取也只匹配这两种研究描述符。对该结算 Job 的 attempt 读取继续要求原 Q21 和 Q77 条件。共装以显式 restrictive `WITH CHECK (false)` 保护 attempt/lease，并以 `staged_o15_owner_job_no_write_v1` 的 restrictive UPDATE 防护阻止 owner 改写 Job。既有 `test_b0_staged_o15_research_owner_coinstall.py` 提供受限 owner 锁、隔离及拒写依据，本轮复跑。
4. 观察器保留原 SYSTEM 租户、READ COMMITTED、attempt 表读访问锁、Q21/checkpoint 与 Job/definition 锁顺序。Job/definition 使用原 `FOR SHARE NOWAIT` 规则。`_stage_o15_gen0_readback_v1` 读回实际 definition、idempotency key、请求、Q21 摘要、Q77 与 Q75 前缀。attempt 缺席与 `current_attempt_number=0` 同时要求。原生队列扫尾事件、知识前缀和锁后数据库时钟均由原方法判定。

## 后继与装配范围

1. 新增 `docs/plans/shadow-execution-owner-20261114/staged-o15-deadline-visibility-successor.sql`，沿用仓库已有 `held-portfolio-inception-mark.sql` 的后继装配方式。在同一隔离库安装事务验证 admin 会话，要求 `CURRENT_USER=SESSION_USER`、`role=none`、`session_replication_role=origin` 及原 superuser。读取完全限定原签名 `dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text)`，验证原 owner、语言、`SECURITY DEFINER`、`VOLATILE`、原 `proconfig` 及 owner 与 SYSTEM 的预期执行 ACL。原 SQL 文件 SHA-256 为 `f33107157be3f70e00070ea8ef48660440aaf78316b32eac230d725531312cfc`。从冻结文件 `$body$` 字节复算出的前驱 `prosrc` SHA-256 为 `9669434d870f3dc1b250d19922f388c254bce2c196622cd08d571a1dbbb6989e`，装配测试与实际 `pg_proc` 读回核对。原签名缺失、前驱或 ACL 漂移、重复装配均终止事务。
2. 在前驱函数体中精确替换一次旧目录 guard，保留紧邻的 `PERFORM a.id ... WHERE false`。从同一目录查询采集每一条 PUBLIC 或 `pg_has_role(current_user, role_oid,'USAGE')` 匹配的 SELECT/ALL 策略，按 C 排序聚合完整策略集合。核对上表中的命令、permissive、USING 指纹、直接角色和 WITH CHECK。角色集合精确比较，`WITH CHECK` 分清 SQL NULL 和返回 `'false'` 的实际表达式，避免 `bool_and` 忽略 NULL。用 NULL 安全的完全相等比较拒绝空集、额外行与字段漂移。继续要求 `row_security_active`、目标表启用且强制 RLS、表 owner 与函数 owner 不同。目录拒绝仍返回 `55000 SETTLEMENT_DEADLINE_VISIBILITY_UNAVAILABLE`。先验证新函数体固定 SHA-256，再从原 `pg_get_functiondef` 做一次替换并 `CREATE OR REPLACE`。安装后读回 OID、函数体及 `to_jsonb(pg_proc)-'prosrc'`，逐项证明只改函数体的目录 guard。原函数主体的其余字节、同租户查询、角色 ACL、表 ACL、RLS 策略与 O44→Q15 CAS 顺序保持原样。
3. 在 `tests/integration/investment/test_b0_o15_deadline_proof.py` 的共享 `install_settlement_deadline_fixture(conn)` 依次装原 `_SQL` 和后继 SQL。原 `_SQL` 与 `_PIN` 保持原值，后继使用独立 `_SUCCESSOR_SQL` / `_SUCCESSOR_PIN` 并复用 `_pinned`。提交前的原始 SQL 身份及历史验收清单保持固定。测试 fixture 模块是新装配版本，在本轮候选中记录该模块新 SHA，而历史 `accepted-C1.json`、`accepted-S1.json`、`accepted-F0-P1.json`、`accepted-P0.json`、`accepted-E1.json` 继续指向旧冻结证据。后继只在本共享入口安装，无 B5 私有钩子或单例用例例外。
4. 正常安装顺序为 `test_b0_buy_fill_review_same_cut._install_lanes` 中的原 BUY、O15 confirmation、dispatch、claim、settlement adaptation、`install_fixture_research_routines`、`install_research_owner_coinstall_fixture` 和其余共装前驱，随后在后续 admin 事务执行共享原观察器与后继。`o15_deadline_witness_install.install_settlement_deadline_witness_fixture` 先委托共享安装器，再装所需 codecs 与 witness。`o15_deadline_commit_install.install_staged_settlement_deadline_commit_fixture` 先委托 witness 安装器，再装原编码器、存储约束、release/commit。任何 `approve_staged_settlement_deadline_fixture` 必须在最终装配之后运行。release 的完整函数目录摘要会绑定新函数定义，现有复核继续执行。
5. 只在 `test_b0_o15_deadline_proof.py` 扩展 guard 漂移及快照测试，复用已有真实 Q21、Q77、原生 sweep、SYSTEM 用户与 `_assert_drift_rejected`。原 O15 proof/witness/commit、B5 和相邻 P09 保持各自入口及业务断言。在合成库单独组装独立 F0、F0 前和历史三行式全目录作为后继的负例。复用当前目录收据和现有 rollback mutation fixture，或在 `test_b0_buy_fill_review_same_cut.py` 增加仅用于负例的显式 keyword-only profile 选项，默认保持现有 F0 共装。只有发生该测试装配变动才在本轮写入范围加入该文件。

### 当前入口清单

| 入口 | 共装来源和后继装配路径 |
| --- | --- |
| `test_b0_o15_deadline_proof.py` 两个用例 | `_install_lanes` → `install_settlement_deadline_fixture` |
| `test_b0_o15_deadline_witness.py` 一个用例 | `_install_lanes` → witness installer → 共享 installer |
| `test_b0_o15_deadline_commit.py` 两个用例 | `_install_lanes` → commit installer → witness installer → 共享 installer |
| `test_b0_unit_outcome_deadline_failure.py` | `eligible.peer.prepare_peer_no_effect` → `_install_lanes`，随后 commit installer → 共享 installer |
| `test_b0_p09_deadline_observation.py` 六个参数化用例 | `eligible.peer.prepare_peer_no_effect` → `_install_lanes`，随后 commit installer → 共享 installer |
| `test_b0_p09_successive_cost_evaluations.py` 估算与实报同市场窗口双签名用例 | `deadline.eligible.peer.prepare_peer_no_effect` → `_install_lanes`，随后 commit installer → 共享 installer |

## 隔离 PostgreSQL 验收

- 对原 O15 proof 直接验证 `false/false`、到期但未扫 `true/false`、原生扫尾后 `true/true`。从独立连接核对相同原 Job/回执，快照覆盖 Job、attempt、lease、Q21、Q75、Q77、Q78 和经济账本。验证 Job NOWAIT、Q21 锁后时间采样、已结拒绝和原前驱/扫尾漂移。在同一权限链中验证真实被领取的结算 Job 的 attempt 对受限 owner 可见，观察入口继续拒绝该已领取义务。
- 对准入共装 profile 以回滚事务测试额外的有效 SELECT policy、restrictive 的 USING 漂移、直接 owner 变为 PUBLIC、租户策略角色变更、租户 WITH CHECK 漂移、共装 restrictive WITH CHECK 从 `false` 变为 NULL 或其它值、FORCE 或整个 RLS 关闭、缺 dispatch。每项预期同一 `55000`，无返回行且原快照一致。独立 `44c7…`、原 `64ab…` 以及 F0 前两行式均要求拒绝。历史旧 profile 如无可执行可信源，用固定输入覆盖完整目录比较条件，同时记录证据范围。
- 复跑 `test_b0_staged_o15_research_owner_coinstall.py`。受限 owner 仍可锁定同租户已准入行，仍能读取允许的结算/模拟/研究 attempt、lease。相同租户无关描述符与其他租户实际键拒绝读取，受限列的更新以数据库拒绝或零行表现，独立会话读回无变化。SYSTEM 绑定 A 租户访问 B 租户以及 app 直接执行观察器均拒绝 `42501`。
- 比较安装前后 `pg_proc`、ACL、所有现有 job 策略、原 dispatch/claim 函数及 O44/Q15 次序证据。证明安装身份/前驱/ACL 漂移以及重复安装均回滚。对 commit、witness 与 P09 入口同时核对最终 observer body 摘要及 release 审核正常。
- 必须运行入口清单中的文件、`test_b0_staged_o15_research_owner_coinstall.py` 与 B5 原三用例。对真实数据库依赖的用例要求零失败、零跳过。双签名用例覆盖同一市场窗口的两份持久评估、各自的估算与实报账单 lineage、相同经济/窗口锚点、独立会话可恢复的两个合成签名及无副作用重放。记录实际测试选择、实跑输出、隔离收据、资源清理、全部改动文件 SHA-256、前后函数体 SHA-256 和审阅结果。

本轮产物是生产可审查的影子候选及合成 PostgreSQL 验收证据。装配入口限定在集成测试 fixture 和 staged SQL。生产迁移、注册、发布、部署、真实委托通道与账户均不在本变更范围。
