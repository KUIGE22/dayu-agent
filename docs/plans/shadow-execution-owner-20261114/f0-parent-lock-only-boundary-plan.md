# F0 父表行锁权限实施计划 r2

## 基线

- 实施工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/B0-B5-PgFixture-worktree-20261118`。规划时分支 `codex/b5-pg-fixture-volumes-20261118` 无变更，HEAD `ad901dc748667cd8c47017d0dc83181b834ab3bf`。冻结前驱工作树 `B0-F0-Predecessor-worktree-20261114` 无变更，HEAD `d45daa49`。
- 原收据 `b5-o15-f0-deadline-owner-write-boundary.json`（SHA-256 `b36460490f4ba52fc95abea7980bd9ba2a64dadc54a802191376ac89f9e7ead6`）记录独立 F0 的 owner 可以实际更新 attempt，而研究 coinstall 拒绝该写入。
- 同 HEAD 的 `f0-four-parent-lock-only-native-receipt.json`（SHA-256 `f0644433a8ee6f017cb4b0872ea7e3c1368687c5ce01c49ee910cb0598b60182`）绑定原生 `0008` 到现行父表安装与试验源码。原 owner 的四项 UPDATE 均命中一行。加试验策略后，四项原生锁仍被取得，第二连接证实 `55P03`，同租户 owner 四项实际写入均得 `42501`，应用角色四项更新仍可命中，跨租户 owner 零命中。试验写入均回滚，SELECT/ALL、ARC 策略、行版本和资源核对一致。
- `f0-four-parent-lock-only-original-b1-compatibility.json`（SHA-256 `07ff213ec5d642edf8b736424e55660af829f2ae742f78ae3cb27b27c95b0f5b`）经原生 `0008` 安装原 B1，再附加试验策略。四个真实 app 例程均成功，ARC 持久版本达到 2，audit 和跨租户对照通过。原完整目录核验器在加策略前通过、加策略后拒绝、撤销后恢复通过，证明实施必须走正常目录核验链。
- `f0-organizations-policy-lock-native-proof-20261118.json`（SHA-256 `10a31b3876e0fbcc4c8b95d9d6eff3dbdebf0ead15ec4037e79fa51002197ea1`）记录原 `0008` 与父表 installer 的两连接试验。裸 READ COMMITTED 可以看到同 OID 的 CHECK 修改前后两种定义，原生 ACCESS SHARE 在先时并发 ALTER 得 `55P03`，ALTER 在先时 ACCESS SHARE NOWAIT 立即得 `55P03`。目录恢复经实库读回。正常安装及已提交 I 的新读回仍需实施后验收。
- 审查输入 r1 SHA-256 `89a1412b4582830346be248d5442f65fb00d498d405a812921f0b31c809b762e`。本修订回应独立审查 `f0-parent-lock-only-boundary-plan-review-20261118.md`（SHA-256 `a87b9adae83ee7daff25cfbbe19b2598ab1ef7514b2c8f0a421b070d799c04d3`）的 M1、M2、M3 与 L1，待复审和实际实施。
- 开工时重核 HEAD、改动面、冻结权限和文件 SHA-256。沿用显式候选 `shadow_f0`、合成数据及单一根事务。试验证据和本计划属于实施前证据，F0/B5 状态仍由原控制文档裁定。

## 目标与合同

四个 B1 入口是 reserve、read、append、reconcile。read 执行读取，其余三个通过组织的 `FOR KEY SHARE` 和 Job 的 `FOR UPDATE` 锁定真实父链，随后按原合同锁定、插入或更新 ARC。PostgreSQL 16.14 要求行锁调用者拥有至少一列 UPDATE 权限，保留现有最小 owner 列 ACL。现有同租户 permissive `tenant_isolation` 也放行真实更新，需要增强原生 RLS 的写后检查。

在以下四个表各新增同名策略 `f0_parent_owner_lock_only_v1`。其唯一直接角色是 `dayu_platform_function_owner`，四项均为 `AS RESTRICTIVE FOR UPDATE USING (true) WITH CHECK (false)`。前半句保留原生锁，后半句拒绝实际修改，tenant 隔离继续取决于原有谓词。

| 父表 | owner 现有锁授权 | 原生锁 |
| --- | --- | --- |
| `organizations` | `UPDATE(id)` | `FOR KEY SHARE OF o` |
| `job_runs` | `UPDATE(version)` | `FOR UPDATE OF j` |
| `job_attempts` | `UPDATE(version)` | `FOR UPDATE OF a` |
| `job_leases` | `UPDATE(version)` | `FOR UPDATE OF l` |

组织归入四表，因为其 `UPDATE(id)` 确实可以命中行。组织测试输入原有同值 ID，排除外键或改键误判。ARC 的 owner 有真实写职责，继续使用已冻结的原 ACL、策略、触发器和 B1 例程。真实 app JobStore 写路径、audit、executor、原生例程和 O15 在 Q15 CAS 前调用 O44 的合同均继续沿用。

## 实施次序

1. **原生 DDL 和完整目录。** 在 `dayu/investment/storage/migrations/_f0_parent_security.py` 定义固定四表名单、策略名及有序 DDL tuple，供真实迁移和研究安装共享。保留原 `_POLICY_DDL` 字节以及由它取锁的行为。按原顺序处理五表原 tenant 策略及强制 RLS，再按四表原顺序创建 guard。非延迟模式在 guard 核验后授予原列权限，真实 U7 延迟模式沿用 `finalize_f0_parent_owner_grants`。扩展 `_assert_security_catalog`，前驱恰五个原策略，安装私有期和最终期均恰有五原加四新。按表名和策略名排序，逐项核对 schema、普通表、表归属、强制 RLS、策略名、`polcmd='w'`、`polpermissive=false`、单一直接 owner 角色及反编译 `true`、`false`。原本完整的 ACL 与角色属性、成员关系准入照原要求匹配，U7 GRANT 前再次验真。
2. **U6、U7、I 和 F/E 绑定物理身份。** `_f0_correlation_v2.py` 在完成定义检查后为四个 guard 取得有序且唯一的表名、关系 OID 和策略 OID，确保归同一物理父表。把它们加入 private/installed witness 比较，I 新增 `b1.parent_lock_policies` 四项，原 `b1.parents` 继续包含 tenant 策略身份。由 `_check_role_dependencies` 精确消费四个本库 `pg_policy` shared dependency（oid、`objsubid=0`、`deptype='r'`、schema、父表名及 OID、策略名），每项正好一次，未知记录仍拒绝。F 的现有角色快照应收录新增四项，E 仍应有原空依赖集合，独立回读同时重比 F、E、I 原字节。相同文本 DROP/CREATE 会改变 OID，U6→U7 witness 或已提交 I 要拒绝。父表原 ACL 和 F/E 历史形状继续沿用。
   - 在 `_f0_installed_receipt.py` 的 `reread_f0_installed_receipt_evidence` 进入首个实库父表目录快照、获取原四表锁和版本表锁之前，显式取得 `LOCK TABLE ONLY dayu_platform.organizations IN ACCESS SHARE MODE NOWAIT`。原全局锁仍先于它。实库 READ COMMITTED 下锁要一直留在同一根事务，防止在定义、OID、角色依赖与端点证据查询之间出现同 OID `ALTER POLICY`。PostgreSQL 16 的 `ALTER POLICY` 与此锁冲突。部分调用者可能已经持有 Job/ARC 锁，NOWAIT 避免与 app 按组织→Job 的锁序等待；inverse 保持其原组织→Job 的排他升锁 NOWAIT 及锁内复验。U7 安装捕获已有组织 DDL 强锁。沿用原四表锁和权限检查；若所需锁无法取得或实际锁身份未绑定，退出当前根事务，拒绝输出 COMMITTED 或 NOT_COMMITTED_RETRY_ALLOWED。持锁冲突保留 PostgreSQL SQLSTATE `55P03`，无权或不满足原 root admission 则按既有权限/准入拒绝。重试需全新根事务重新核验，前驱及 `_LOCK_PARENTS` 源字节保持原样。
3. **逆迁移。** `_f0_inverse_ddl.py` 依现有顺序在所有相关强锁下两次查验安装 I、空数据和原依赖。用定表定名的 `DROP POLICY ... RESTRICT` 删除四个 guard，后续依原流程恢复五项 app tenant 策略、原 ARC ACL、撤销 owner 授权并核对角色共享依赖为零。现有 `_assert_no_foreign_dependencies` 校验删除的 outcome/B1 对象与新 ARC 列槽。四个 guard 以常量表达式依附保留父表，使用自身的 I 验证和显式受限删除。原 `installed=False` 校验要证明前驱策略与 ACL 原样。退休 `0008`、保留 `0007`、保留 `0006` 均通过现有 verifier，新 op 重装产生新的物理 guard 和回执。
4. **候选源权威。** 更新 `_f0_alembic_source.py` 里确实变动文件的 byte count 和 SHA-256，BODY 包括 parent security、correlation v2、upgrade DDL 和 inverse DDL，ORACLE 包括新的 installed receipt 读锁，CALLBACK 包括变动后的 migration attempt。维持顶层已加载函数与冻结磁盘字节的验证，并补下面两个实际绑定。
   - 在 `_f0_parent_security.py` 提供顶层校验函数。严格读取运行时真正会被消费的四项 tuple（四个精确 str，按下文 UTF-8 分隔方式与独立字面 pin 比较），返回核验后的不可变快照。 `apply_f0_upgrade_ddl` 在任何候选 DDL 及 `install_f0_lease_release_guard` 之前调用同一函数，保存局部 tuple 并将它传给父表安装实际执行，不再重新读取可替换全局值。Alembic normal source admission 也核对升级调用绑定与真实模块中经已加载校验的函数一致。父表 installer 的直接调用按同一校验取 tuple，研究路径使用相同有序字节。
   - 保留 `F0CorrelationV2InstalledWitness.receipt_fields` 时，在 `assert_f0_alembic_sources` 对该方法追加受限校验。按现有 `_assert_operation_methods` 做法从已核 `_f0_correlation_v2.py` 编译物取实际类和方法的 CodeType，核对唯一 method code、类、模块 globals，以及 `_f0_installed_receipt.py` 所消费的类/入口绑定和作用域。确认 B1 真正输出新字段并写入 I。F/E 由其已核顶层角色读取和写入进入 I 复验，继续比较真实 owner/executor 角色目录快照；只补本次新增投影所经加载绑定。保留磁盘文件不动，分别向加载 tuple 追加有副作用且通常不影响 catalog 校验的 COMMENT，及替换实际加载 class method 使它省略新字段，走真实 Alembic，断言第一条候选 DDL 前退出，前驱目录、角色和已封存锚与回执原样。追加 SQL 的反例也要确认注释未执行。
   - `_f0_migration_attempt.py` 为本基线完整四元组增加明确历史项，供原合同识别已封存旧 R 或恢复既有 attempt，保留早期固定四元组。该基线已支持 EMPTY、0006 DOWN 和 0006 re-up，勿归入禁用早期组。新硬化 verifier 核验旧 I 时，缺实际 guard 必须失配。已确认未提交的旧 attempt 用旧 UUID 读回，随后新源码使用新 operation UUID。当前候选 0010 适用可新建或可按原权限退休的隔离库。需保留合成旧库历史时，用旧冻结工件和原锚先作受支持的空数据退休，再由新工件从 R 原生升级。若需保留在线旧 0010，需另立受控同头后继或显式 revision。所有历史 `0001–0008`、原回执与锚保留为只读。
5. **研究安装真实入口。** `utils/install_shadow_research_staging.py` 保留原 `_F0_PIN` 对原 tuple 的核验，对共享的四条 DDL 另设固定有序 pin，再把四条插在原 tenant 策略后及 owner 列授权前。返回整批 SQL 的新有序 SHA-256。安装器在全部 DDL 完成后的根事务内查询并精确核验四个 guard 的物理关系、定义和直接 owner；合装允许已批准的其他策略，仍让真实 F0 使用完整闭集校验。两者可共用同一 catalog 投影以避免重复规则。 `tests/integration/investment/o28_research_parent.py` 从相同 tuple 安装；两条正常入口 `python -m utils.install_shadow_research_staging` 和 `platform worker --queue shadow-research` 均纳入验收。
6. **O15 叠加与签发。** 冻结 coinstall 的 attempts/leases restrictive ALL policy 已带 `WITH CHECK (false)`，job_runs 已有 restrictive UPDATE；新增规则和这些既有规则按 AND 共存。 `staged-o15-deadline-visibility-successor.sql` 的三项政策精确清单只读 `polcmd IN ('*','r')`，且核对 role、USING 与 CHECK 摘要；四个新 UPDATE guard 不纳入该过滤。原观察器仍应拒绝未经批准清单的 standalone profile。 `_settlement_deadline_catalogue_sha_v1()` 另会计入 job_runs/job_attempts 的所有策略 OID 和定义，正常隔离库必须在全部 DDL 后由原独立 reviewer 签发 fresh release，不复用旧签发。通过原入口验证与不同目录摘要绑定的 release 被拒绝，并使用有效新 release 回归正常 worker。

### 冻结研究 SQL 包和输出

锁定四条新增语句的生成字节。表名按 `organizations`、`job_runs`、`job_attempts`、`job_leases` 顺序逐项代入，均为 UTF-8 单行，无前导空格、行尾空格或换行，保留 SQL 结尾分号。用既有 `_bundle_sha256` 的 UTF-8 语句间 NUL 分隔格式计算。

```sql
CREATE POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.<table> AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
```

在干净基线用实际 `_load_bundle` 和固定文件归档离线读取全部 49 项并核对现有 stdout 摘要，再将四项插入原 `_POLICY_DDL` 后、首项 `_OWNER_GRANTS` 前，顺序复算得到下列固定值。

| 源包 | 项数 | SHA-256 |
| --- | --- | --- |
| 原研究安装整包 | 49 | `0c9e5c48d903c2d0585b8ca97aaa5ab6f32ff9798f92d2ce2764d965402ee027` |
| 新父表 guard 子包 | 4 | `4f9db647d486497efc446470c2c0d8b3ab66296da40af3ed9887318bc933a9c4` |
| 新研究安装整包 | 53 | `951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac` |

`test_b0_shadow_research_continuation_worker.py` 的 `installed_research_pg` 在约第 400 行更新 stdout 显式文字为 `SHADOW_RESEARCH_STAGING_INSTALLED 951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac\n`。实际最终磁盘源重新独立算值，并与出包、字面断言、命令回读三方一致。原 `_F0_PIN` 继续核原组，新增子包由正常 Alembic 和研究 installer 共享相同四句有序 SQL 字节。其他归档、冻结 SQL pin 和 CLI 参数继续沿用。

以下四组摘要来自基线实际磁盘。55 份相对路径的长度与 SHA-256 逐项核对后按原顺序复算，可为旧 R 白名单项交叉校验。

| 组 | SHA-256 |
| --- | --- |
| 环境 | `ed96eaf9e6b625e25d9f766c3e9183d25b1537eb51c5bc4afbba8fc8cf044f3d` |
| 回调 | `cf42a021e514acfcfb14df8d4664efeb63426bdd0f34a42ca87a83d60e44d455` |
| oracle | `d68b4f3fc03d24457e9aeadf35e1e804486b0234c2da33567123178ecd2064af` |
| 正文 | `e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44` |

## 单库验收入口与固定装配顺序

新增一个隔离集成用例 `test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5`，直接用 `test_b0_shadow_research_continuation_worker.py` 的 `installed_research_pg`。该 fixture 只启动一台 PostgreSQL 16.14、创建一个业务测试库、通过真实 Python 模块 CLI 安装，产出同库 admin 和受限 app。复用子安装器、数据种子和断言到这个用例。用专用 DSN 在 app、SYSTEM、独立 reviewer 和冷读连接间仅换角色/连接身份，记录数据库名、数据库 OID、实例身份、各后端 PID 和角色 OID，凭据不进回执。现有 `shadow_v6_candidate_pg`、`normal_settlement_pg`、`economic_replay_pg` 是分立底座，仅保留为补充回归。

1. **CLI 底座和只读核验。** 在空库运行 `python -m utils.install_shadow_research_staging --database <独占库名> --archive-root <固定归档父目录>`，由 `DAYU_SHADOW_RESEARCH_INSTALL_DSN` 传入同库连接。记录退出码、整包摘要、四 guard 身份和 ACL、原 ARC 策略以及当前 O15 确认、dispatch、claim、研究 coinstall 身份。保留原重复执行拒绝。后续顺序沿已有至少两条成功路线的独立接缝组织。 `shadow-three-cli-cold-start-x2tdbm6s/receipt.json` 证明 `test_o16_assembles_market_evidence_for_complete_mixed_cohort[citation-rejected-buy-outcome]` 从同一个 CLI fixture 运行真实 research、execution 和 settlement CLI；`b5-o15-visibility-serial-retry-d7krmwec/receipt.json` 证明 successive-cost、deadline-failure 和 P09 recovery-reviewed 原保护路径可单独跑通。两份旧回执未声称同一次实库。
2. **O44 和原正常结算。** 同一 admin 引擎按通过的混排 CLI 路径装共用经济前置。以 `test_b0_o26_eligible_preproposal_sources.py` 的 `_stage_preproposal(..., system_auth_installed=True)` 已采用的公开 BUY 部署链为起点。其下游 `test_b0_shadow_buy_locked_capture._install` 已从冻结 `06-O44-complete-proposed.sql` 就地装 O44 两个正文，源 SHA-256 `1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b`，读回原两个签名 OID、owner、非正文元数据、私有 ACL 和生效正文。再沿混排现有受保护 SELL 和 BUY 顺序准备共用经济链。装原 O15 T1 适配时用 `install_native_buy_settlement(..., job_routines_installed=True)` 的已经验证支路，检查原/后继 planner 正文 pin；按既有混排语义加 assessed BUY 后继一次。必要的现有恢复读接口由 `install_staged_o15_recovery_fixture(admin)` 增补，核对其原 app-only 入口。CLI 已经装入 SYSTEM auth、原确认、dispatch、claim、F0 研究四函数、O01 和 coinstall，遵循已通过的 `independent_install=True` 分支逐项核验后跳过重装。避免把旧 `execution._install_lanes`、`prepare_peer_no_effect` 或 `stage_pending_settlement_job` 的全套底座直接叠加。需要时从原入口提取仅业务种子或仅未安装的一段，保留旧调用者现有契约。
3. **Deadline 和 B5 依赖。** 把 `install_staged_settlement_deadline_commit_fixture(conn)` 当作唯一的原生 deadline 扩展入口，先原 proof/visibility successor，再 witness codec 依赖、planned-values 和 preview，再 trace codec、固定 validators、receipt、原 Q02/knowledge storage guards，最后 release→artifact→knowledge→checkpoint→commit。只调用这个总入口一次，由其调用 proof/witness。P09 入口按 `test_b0_p09_deadline_observation.py` 中已通过的依赖次序，先准备同单位 pending outcome 和 publisher predecessors 再执行 `_DEADLINE_OBSERVATION_PINS` 与 V5/V6 publisher 追加项。混排补充依赖按步骤 2 引出的既有 `citation-rejected-buy-outcome` 冻结清单准备；共有路径按来源和对象领用一次。为这一集成测试固定每步有序源路径、SHA-256、预期未装或原确切已装对象，与涉及的表、策略、函数和 trigger 的读取证据。已有对象需核对原身份、正文、ACL 和 trigger 启用语义才跳过重复安装；例如若原 Q02 guard 已由混排底座装入，按同源 pin 和 ALWAYS 状态核验再跳过该单一 DDL。目录或安装依赖无法并装时，记录具体来源和目录差异并修订受控计划。整套 owner 权限不因测试路径拼接而扩大。
4. **旧与新 release 的不可变生命周期。** 在步骤 3 的 deadline commit 包可用之后，保留一个实际在 `dayu_platform` 或 `dayu_shadow_execution` 登记函数的 P09 deadline/publication 后继步骤待装。用原 `approve_staged_settlement_deadline_fixture` 的独立 reviewer 登录，对合成租户 A 首次签发当时目录 A 摘要，另读整行。完成该固定后继步骤及所有剩余 DDL，再读并确认目录 B 摘要不同，冻结最终目录。用 A 的原 SYSTEM 登录走原 `commit_staged_settlement_deadline_v1`，预期 `55000/SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE`，冷读 A 原签发行和业务表原样。收集试验中的具体已变化 catalog 对象。独立 reviewer 另对合成租户 B 的实际 SYSTEM 登录首次签发最终目录 B 摘要，进入同库正向测试。验证应用或错误 SYSTEM 失败、租户 A 的不可变原行不被更新/删除、再次 INSERT 至同一租户不能取代旧行。A、B 各自真实 Q21/Q77/Job 履历由原合成种子产生。若选定的最后步骤实测不改变原调用采用的 hash，应选另一个已知纳入摘要、已审的末段对象，复查固定装配序。签发租户 B 之后只做正常业务 DML、冷读与重放。
5. **真实业务和冷读。** 在最终目录下，复用 witness 与 deadline commit 测试的正常 SYSTEM 调用、原 app JobStore、due 前 witness、实际 deadline 后的 preview/atomic commit 以及提交后丢 ACK 并按原身份恢复；从冷连接对照 Q02/Q75/Q78、Q21/Q48/Q77、原 Job/lease 及原父行，检查只有允许的事件和证据推进。B5 用正常已装 CLI 再走代表性的混合 `citation-rejected-buy-outcome` 至同库原混排 brief/outcome 和实际 BUY/SELL/不合格成员读回；代表单笔复用原 `unit outcome deadline failure` 或同组合 P09 recovery-reviewed 的真实发布和 app ACK。对同库正常结算另验证 O15 内部 `_append_shadow_projection_receipt_v1_internal` 位于 Q15 UPDATE 前，并复用原 CAS 观察器 SQL，将测试触发限制在指定合成租户和指定结算 Q15 行/前沿，所有观察器 DDL 在 fresh release 前完成。用同库原经济父对象验证 O44 ECONOMIC、LOT 和 CASH/QUANTITY RESERVATION 的首次和重放链，保存原作用域键、头与父回执的 ID、序号、哈希及差分。提交 ACK 用真实 commit 后丢包装响应，关闭初连接，由独立后端以原键恢复并核对数量、摘要和事务身份。最终回执逐项记录数据库 OID、CLI stdout、已安装四项策略、O44/O15 正文、release A/B 绑定、原 worker / SYSTEM 登录角色和结果。不同底座上的单项结果无法补齐任何同库缺项。

## 验收要点

- **角色和原生锁。** 扩展 `test_b0_f0_parent_security.py`。独立真实 PostgreSQL 16.14 中种两个合成租户。用特制测试会话进入 NOLOGIN owner，查实际 `current_user`、`row_security_active` 和列 ACL。逐表取得正确原生锁，第二连接以 NOWAIT 或短 lock_timeout 证明锁实际取得。对真实同租户行，三张 Job 表分别提交改值和原值 UPDATE，组织对真实行提交同值 ID。savepoint 中证明原生 RLS `42501`，回滚 savepoint 后让外层事务正常结束，独立连接读回目标及关联 bytes。跨租户四行不可见、不可锁、不可改。真实 app 登录用既有 JobStore acquire/heartbeat/finalize 等路径更新真实行和版本，检查 audit 与 executor 可见性及原授权。
- **ARC 和故障落点。** `test_b0_f0_correlation_v2.py` 走真实 app 的 reserve/read/append/reconcile，证实合法 ARC insert/update、终态和原幂等合同。结合 `test_b0_f0_single_transaction.py` 等覆盖缺规则、错角色（app、PUBLIC、owner 加 app）、错命令、permissive、错 USING、错 CHECK、ARC 同名策略、额外策略和已安装时增加 role membership。覆盖 U6 后和已提交 I 后分别同名同义重建的 OID 漂移，验证准入拒绝前后状态、授权与回执。
- **已提交 I 的组织锁。** 用真实 Alembic/锚安装并提交。两连接同步，在读者完成 guard 定义快照、尚未读完 OID/F/E/I 时，让另一个事务尝试同策略 OID 的 `ALTER POLICY ... WITH CHECK (true)`，以及独立变体 `ALTER POLICY ... TO dayu_platform_app`。DDL 应出现原生 `55P03`，锁查询显示实际组织表持锁 PID 和 relation OID，读者保持清洁 `COMMITTED`。用进程同步点和 lock timeout 触发。反向顺序先让 ALTER 持有排他锁，规范读者 NOWAIT 立即得到 `55P03`，没有成功或可重跑分类。分别在 DDL 回滚和提交后由新连接以原 UUID 再读，前者正常 `COMMITTED`，后者虽保留相同 policy OID 仍拒绝已封存端点，恢复定义和角色原值后才重新通过。缺组织相关权限或缺失物理锁见证的连接按各自阶段拒绝。逐字节比较前驱 P/B、原 migration 源和原 attempt/I/F/E，确认并发探针无持久回执写入。
- **实际 Alembic 和历史。** 跑 `test_b0_f0_alembic.py`、`test_b0_f0_alembic_empty.py`、`test_b0_f0_alembic_reup.py`、`test_b0_f0_alembic_retire_0006.py`、`test_b0_f0_alembic_retire_0007.py`、`test_b0_f0_alembic_reup_0006.py`、`test_b0_f0_alembic_reup_0007.py` 与 `test_b0_f0_inverse_ddl.py`。证明实际安装/退休提交 ACK 丢失后以原 UUID 独立查 `COMMITTED`，途中失败不前推 P/R。隔离旧工件生成真实旧 I 和 R；新 verifier 拒绝把旧 I 认作硬化端点，允许从固定旧 R 生成新 I。反向核对老 P/R/I 文件未经改写，源 pin 漂移在第一条 DDL 之前拒绝。
- **原生合装。** 执行上一节同库入口，再以 `test_b0_staged_o15_research_owner_coinstall.py` 与原 deadline/worker 共装回归补充矩阵。安装 pin 漂移在执行前退出，安装末段强制错误后冷连接确认 schema、roles、policies 一起回滚，原空库可由正常 CLI 重试。
- **静态检查和说明。** 在该工作树用已核版本的项目虚拟环境 Python 执行 `python -B -m pytest`，跑变动模块的单测与原生目标集。现有虚拟环境位于 `/Users/wsk/workspace/dayu-agent/.venv`。运行 `pyright`（当前 1.1.408）覆盖所有改动 Python 模块，最小 PATH 保留 `/Users/wsk/.local/bin` 中已安装的 Node 22.22.2。核对 AGENTS 单文件覆盖率目标 `>=80%`，现有 util 默认豁免沿用，已有相关 CLI 真实回归仍必跑。检查 `tests/README.md` 的 F0 权限、真实 CLI 安装和新增同库测试说明，只同步实际变化。普通 init 使用原迁移目标，本切片保持显式 shadow profile。最终运行 `git diff --check`。
- **证据。** 保存最终 HEAD、允许改动和 SHA-256、四组候选源包、原与新增 SQL 子包和整包 SHA-256、实际命令及退出码、原生实例版本、四表策略和角色证据、独立回读及业务行结果。保留临时试验和真实入口各自的回执链。按最终磁盘实施结果独立审查，公开剩余 H/M/L 为 `0/0/0` 时才能放行本切片。

写入范围集中在 `_f0_parent_security.py`、`_f0_correlation_v2.py`、`_f0_installed_receipt.py`、`_f0_upgrade_ddl.py`、`_f0_inverse_ddl.py`、`_f0_alembic_source.py`、`_f0_migration_attempt.py`、`utils/install_shadow_research_staging.py`、上述 F0/staging 测试及为单库接续必要的测试装配/种子、适用的 `tests/README.md`。若新证据字段需要其他改动，仅加入实际消费者及相应源码 pin。冻结研究 coinstall/O15 SQL、原历史工件、真实数据和 release 记录不在写入范围。回退遵循原根事务与原生 inverse，已提交合成库先核验原空数据前提和锚。遇冻结漂移、旧 R 无法读回、ARC 或原 worker 的实际写路径中断、或需在线保留旧 0010，先保全原库及回执并登记具体阻塞。
