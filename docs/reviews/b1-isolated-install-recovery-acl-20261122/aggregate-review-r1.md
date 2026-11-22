# B1 隔离安装登记与 job-scope 恢复读 · 独立 Aggregate Deepreview R1

## Findings

**未发现实质性问题；本次 aggregate 独立审查结论为 pass，开放 H/M/L = 0/0/0。** 结论针对下面固定 base 至 HEAD 的完整分支变更及已保存的组件原生证据，供 controller 裁决后续 aggregate gate；审查员不自行关闭 gate、提交或宣告总目标完成。

历史 finding 状态按后续文书映射：B1-M1 已在 R1 计划/复审中修复，B1-C1 已在 fix-r1/code-rereview-r1 中修复；首轮三项客户端百分号占位符失败由 fix-r2/code-rereview-r2 修复并由第二轮完整 16 项验证。本报告不改写旧报告中的历史 fail 或待验标题。

## Scope 与冻结身份

- Mode：current changes，**aggregate**；selected base 是本单实际产品基线 `505c4338d25640d2d37efc399d8a510443992cd3`，tree `309c1b52e785b89d3658618bfee4c977e405ca78`。未选择 main，也未仅比较上一次 slice。
- 工作树：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-B1-Isolated-Install-Recovery-ACL-worktree-20261122`。
- Branch：`codex/o16-b1-isolated-install-recovery-acl-20261122`。
- 已接受 slice HEAD：`15d40ba2de05222f32f89af8185f800dd6bbb2ef`；tree：`84aff95299a1affc9d645af925658ece6c4d18ff`。开始时 clean。计划接受 `20e1b85`、前驱澄清接受 `79ef9d1e8d0897b361927cd41da81b23df99877e`，再至此 slice 的三笔提交均纳入审查。
- 完整 diff 为 20 个新增文件：2 件产品/测试和本目录 18 件计划、R0、修复、独审及原生证据；无既有产品、原 395、原 90 资产、主设计、经济写、reconcile 或 guard 修改。
- 已读本工作树 AGENTS.md 与指定 deepreview 指令。按本 handoff 明确约束，固定输出名为本报告且不读取时钟；没有另启动 Gateflow、再委派、执行 pytest/PG/VM/网络/provider/peer/clock、commit、push 或 closeout。仅进行源码/目录证据静态读取、摘要复算、Git diff 和报告写入。
- 唯一允许新增文件：`docs/reviews/b1-isolated-install-recovery-acl-20261122/aggregate-review-r1.md`。Parallel review coverage：无，本审查员独立走读所列链路；其它工作树/R4 QA 未触碰。
- Included：安装拒绝门、五表及不可变/RLS、实际 LOGIN/SECDEF/ACL、控制面清单与代链/终止/撤销、RC/RR 读取与异常、测试强约束、原前驱真实性以及本轮保存的原生原件。
- Excluded：完整 O16/cohort D.2 安装、O20 consumer 四写、Host A2、PG 外原件保全、C1/provider/V9/Q32 及最终投资闭环；不授予原 Host peer 资格实验任何重试或替代权限。

两件最终产品输入均独立复算：

|文件|字节|SHA-256|
|---|---:|---|
|`docs/plans/shadow-execution-owner-20261114/staged-o20-b1-recovery-registration.sql`|36878|`1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8`|
|`tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py`|68490|`c6e224d83a7d44a918fc692e833a4cd15d325e881a28fb00944cc0f4d4ad1c9e`|

以下为本 aggregate 所纳入文书/证据的完整实际输入身份，包含保留原字节的历史文书：

|本目录相对路径|字节|SHA-256|
|---|---:|---|
| `code-rereview-r1.md` | 7719 | `661e58a6e179ec34bd2de829093c365519fc46de2e2b325e4df70f86eefef4c9` |
| `code-rereview-r2.md` | 4179 | `b40947fb867d9e4ac679df0dbd8e16c27fb12d9271da4db4b767a951e8d129c8` |
| `code-review-r1.md` | 11076 | `4403206c2e60a044e6e76defc2a71b697b6ca04697cb0f88a3f807b8e222aa6f` |
| `controller-native-accepted.json` | 781 | `551eb59256d0a18ab1c7994c42f2d552950ff9caefd41809bface97c00ccf8f0` |
| `fix-r1.md` | 3768 | `5e54f25ed2c29000f5a9792564fba586121242f17ff7195ada7d53403f4aaaf5` |
| `fix-r2.md` | 2792 | `0510f4fce5917485f9bf39de7c164c63cdbc39474afe3d9a84cec0a084991f8c` |
| `fix.md` | 1942 | `77f6f3d105e8d03ad6842d432d74d53467ac77ca63dd8b86c731eba6c08681fe` |
| `implementation.md` | 5378 | `bca80cb73dd63440422254125af97b732dec19c2f77e4e90b9a2dcfbb4600e31` |
| `native-acceptance.json` | 13636 | `5e62ef72d47934e9c23e3d92c00027094eb41970568f123564423fd7d7d976ed` |
| `native-witnesses.json` | 3610 | `75660634817db07c50c5340450faa7b7de3046d99f0cbaa285abf8efca2cc89b` |
| `plan-rereview.md` | 6400 | `d59f0121a414bde066e49297d5a286083a1e7a94252e8da9fd61a042c1862d36` |
| `plan.md` | 25312 | `55c9d93db87bd773704ee602e96cc2b3dd219a2eeaf8de8e865096fc744905d2` |
| `predecessor-clarification-review.md` | 7677 | `fdd2c3ac177c486949e0d30af27ec2db54591b61634df199e00f3028f83e771b` |
| `predecessor-clarification.md` | 6442 | `914ffba3c3fb03728067ca00c99f471f2d4335c688f2b47c7f95a50d18bdecfe` |
| `r0/plan.md` | 21546 | `5b8554d53b4389332b94cc89d61caecc72b5bc9b56647a52ab6d3e716a793408` |
| `r0/planreview.md` | 10434 | `4e529c8ec110bcb91a078e0012ccaa3e22f9fb4d398545ac922a764e4c482b87` |
| `r0/source-freeze.json` | 31849 | `0ba03014378882c18d00bdf5c51a39788768517e7f82cdae86315abef37790b2` |
| `source-freeze.json` | 34743 | `57dc538600773a14e7e5ce2fe33bc7f36131235387f199c9eb2ef9716a07b696` |

## 真实入口与对抗性核对

### 安装、前驱与最小权限

沿新测试 `registered_ledger:539–581` → 原 `_install_predecessors:152–169` → `_prepare_issuance:500–509`/`_issue_originals:482–497` → 原 `_seed_case`/`_install_issuer:172–186` → 真实 app 发行/独立读回 → 原目录冷读 → 单独 `_install:217–222` 事务走读。原 `test_b0_shadow_execution_v6_boundary.py:124–166` 的 bootstrap/395 自带事务由 AUTOCOMMIT 执行，七份 v6 与原 job-owner-access 同一事务；B1 没有重排此链、重复裸 CREATE 或收养对象。新 SQL 在登记之前创建角色/对象且同笔事务失败回滚，控制面不是新登录可调用 RPC。

SQL:9–75 核 PG16.14、current/session/role/origin/temp/RC 条件、原 NOLOGIN owner 零成员、原 issuer/encoder/reconcile/guard 摘要和配置、原 Q29/Q30 ENABLE ALWAYS、RLS 与原列锁权限，并拒绝同名新角色/schema 和危险默认 ACL。SQL:80–239 的五表保持精确外键、唯一首代/后继、单例、非零/长度/范围约束，全部 FORCE RLS、ALWAYS 拒改和拒 TRUNCATE；`tenant_lock` 的 WITH CHECK(false) 与原 owner 仅 UPDATE(singleton) 支持行锁而不开放业务更新。新登录仅 reader 获两入口 EXECUTE，relay 只有原数据库 CONNECT，helper/trigger 无 PUBLIC 或两登录 EXECUTE。

重新挑战原 B1-C1：SQL:443–463 以两新角色实际 OID 核所有字面 dayu_ 业务 schema；schema USAGE、普通/分区/视图/物化视图/外表的整表及全部有效用户列权限、序列 USAGE/SELECT/UPDATE 均受检。关系检查不以前置 schema USAGE 或 RLS 可见性代替底层授权检查，不只看 relacl 或表 UPDATE。命中仅拒绝安装，不撤销或修补既有 ACL；原 owner 原表权限没有扩大。冻结业务 namespace 都在该保护集；此谓词不被描述为适用于未来任意 namespace 的普遍权限审计。

### SECDEF、授权与信息边界

沿 SQL:267–355、357–423 的真实入口逐项追踪：形状错误为 22023；实际 session_user/current_user、角色属性和成员、role=none、origin/no-temp、合法且相等 tenant GUC、事务模式先检查；私有 `_read_registration_v1:242–265` 再核实际 DB OID/name、reader/relay OID/name/属性/成员、完整五字段 K、源 admission 与永久撤销。授权缺席统一 42501 且不访问业务表。输入未被打包到任意 payload，未接受 token/Host/ledger override。搜索路径固定且业务/新表全限定，私有 helper SECURITY INVOKER 且不对 reader 暴露，不能绕开 outer 预检。

授权后才查询 Q29/ARC/account/reservation，返回 ABI 仅十个登记字段加 Q29 state/row_version，不返回 lease token/digest、Host proof、permit、CONSUMED/UNCONSUMED 或可派发对象。安装 cluster identity 由部署方验证，reader 未被授予 pg_control_system()；本库 OID 不被用来声称跨克隆身份。凭据生成/短期真实登录位于测试:372–437，verifier 留在驱动调用、错误安全归类，Engine URL 不装入口令；原 claim/token 的发行错误通过 :500–509 的内层处理边界只交付类型、位置与 SQLSTATE。审查未输出 DSN、verifier 或 raw token。

### 登记、代链与撤销状态机

测试私有控制面 :225–369 每次重验原安装身份，先独立 FOR UPDATE 锁 ledger，再用下一条语句读实际双角色和唯一尾。清单摘要是确定性无 LF UTF-8 合成文档；数据库 OID 不由一般 caller 提供。首代/后继、原尾终止、generation+1、floor 不回退、相同 floor 同 head、增长的独立合成连续观察、重复 UUID、CONTINUITY_LOST 吸收终止均沿实际条件校验。终止与新代可同事务回滚，不把 floor/hash 冒充真实 A1 历史。

grant 在锁内要求现行未终止源尾，并按完整 K/PRIMARY 非锁查询真实 Q29；revoke 以完整 ledger/reader/K 插永久记录，历史源结束不妨碍撤销。控制面只锁 ledger，未反向获取 Job/预算锁。grant PK/永久 revocation 不允许同 K 复开；另一个同租户 job 独立。两 writer 竞争首代/后继和 reader/revoke 两种锁先后均有测试，不以单线程模拟竞争。

### RC/RR、锁顺序与错误边界

RC 在 SQL:305–311 对 ledger FOR SHARE，**随后独立语句**读取授权。它与控制面 FOR UPDATE 冲突：撤销先持锁时，等待后的授权查询使用新 RC 快照；reader 先持锁时，撤销必须等事务结束。随后先非锁定位 Q29、调用冻结原 reconcile，再沿原 issuer:286–309 的整组键顺序锁 account SHARE、reservation SHARE、invocation UPDATE；锁后 Q29 全行与初始 route 对比，ARC 原 attempt/fence/token 摘要及账户/预留身份均同源核验。没有依赖某 Q29 state 跳锁或走成功旁路。

独立读取 `_f0_correlation_v2_sql.py:1626–1955` 中实际 reconcile 字面量，prosrc 精确 SHA 为 `8f724ea803d17d2dc89faf12ba073614257e78a4b5cd8b2f71a85bd05688c5cf`，与安装 pin/实际目录相同。该函数按 root KEY SHARE → Job/current/history attempt/lease/ARC 原顺序取锁并核谱系，函数体没有 INSERT/UPDATE/DELETE。原白名单是 13 条；B1 只在 reconcile 调用边界精确将其中三条转 55000，其余十条及已包装 JOB_REPOSITORY_FAILURE 原样传播。原函数 OTHERS 会包装 55P03，query_canceled 的 57014 不被该处理器吸收；不能将其已删除的 DETAIL/HINT 或根因重新推断。ledger 和原函数之后三组锁保留自身原 SQLSTATE。

RR 是 STABLE SECURITY DEFINER，在 REPEATABLE READ READ ONLY 下仅普通查询同快照授权/Q29/ARC/预算，不调用 reconcile、不取 tuple lock。旧快照可看到撤销前 scope 是明确合同，不是当前权限；撤销后冷读必须新 backend/snapshot。测试 :875–881 确实同时保留旧 RR 和另开新连接拒绝，未通过自动降级重试掩盖差异。没有把 RR 读值当消费资格。

## 测试与原生证据的独立核对

审查员没有新执行测试。以下是对已保存原件的静态独立复核，不是重跑结果：

- 原生目录：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/b1-native-acceptance-2/`。真实镜像记录为 PG16.14、arm64，固定 image ID `sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`。
- 第二轮 native-result 与 repo native-acceptance 均为 `5e62ef72d47934e9c23e3d92c00027094eb41970568f123564423fd7d7d976ed`。独立解析原 `junit.xml`，SHA `cedf3954d11b527972fec0b6994972c1205f331fe2735aa9302bf8203d8c0700`：16 testcase，0 failure，0 error，0 skipped；pytest exit 0。source-pre/post 都是 `6caf6b84a208e2788f80cda7ec9363c17710e78bea2756a6684e28b8c884c11c`，实际新 SQL/测试 SHA 与当前最终输入一致。运行发生在 79ef9d1 上的冻结候选；之后 15d40ba 接受的是相同产品字节，不误称测试直接执行了新提交号。
- 原生清单列出的 52 件 diagnostic 均逐件回读、大小和 SHA 匹配。原 raw log 仅按 bytes 核摘要 `761b289842444dc5d20d60cf43539e62392d67798c411733a166d6d46090c9ed`，label events 为 `8bce9b36c3423a31570706def70c3568a1a8e30ea74d42e3287501d12b8f5d51`；没有打印日志秘密。运行前后 own-label 容器/网络 inventory 相同，post 回执 equal_to_before 为真。
- 正常样本实际安装前后 catalog 中原 database/member、183 项原列锁权限、原函数目录、原三个 guard 与原 parent-lock policies 相同。实际新双角色为独立 LOGIN/NOINHERIT/无高权，真实登录见证 SHA `6d85f4e16bac1c925d53227b047daf01acf54e5c910a484610def4fbcaa9c79d` 与 native-witnesses 的 reader/relay 独立 backend/角色 OID 同源匹配。新 reader 函数实际 definer/volatility/parallel/search_path/row_security 与预期一致。
- 三泛化权限负例均回读原件并与 native-witnesses 完整 observation 比较一致。两新 OID 各自有真实 NOTICE：列 UPDATE `(1,0,0,0)`，表 SELECT `(0,0,1,0)`，序列 USAGE `(0,0,0,1)`；四位依次为列 UPDATE、表 UPDATE、表 SELECT、序列 USAGE。每例最终精确 55000/B1_INSTALL_ACL_INVALID，两角色/schema 全缺席，安装前独立误授 ACL、原 Q29 OID/ACL/guard 均保持。实际 Q29.state 定向误授**未执行**，不将泛化例称作已做该实验；Q29 与见证普通表同 namespace/relkind，SQL 逐实际 OID/全部有效列走同一权限谓词，因此足以回归 C1 本身。
- 16 项包含真实正负登录/读、直接 ACL/immutable、历史读与永久撤销、RR 旧快照/新连接、两种 revoke 锁序、first/next 竞争、source 缺失与拒绝优先、OID 更名重建、DDL 故障回滚、floor 连续观察及三权限负例。锁诊断测试 :940–964 用实际 blocker/PID/第三 backend pg_blocking_pids 确认等待，区分 ledger 55P03、原 Job P0001/JOB_REPOSITORY_FAILURE、后续 account/reservation/invocation 55P03，以及 ledger/Job/account 的 57014；失败事务 rollback、另一连接 NOWAIT 可重取、逻辑前后像相同。断言没有为了过测减少返回列、错误码或原业务保护。
- 首轮原件仍保留：native-result `7c23323c21011173293c0bff664e3a928326b7235972b1ae8d1073e0dedb9be1`、JUnit `cdd628f47cdd32d42cf72b2553afee37b2db042b6e35a419ad0602d668ac6b3a`，实际 16 项/13 通过/3 客户端失败/0 skip。修复只是观察器 DDL 调用新增 no_parameters，PL/pgSQL 六个百分号及安全断言不变；本次以第二轮完整 16 项为证，不拼接旧 13 项。
- 本片 source-freeze 的 12 份原 Git 源从 selected base Git 对象和工作树分别复算，10 件外部原文书与 90 项归档实物逐件复算均匹配。这里的 90 只证明原 bytes 未动；实际运行的是经澄清接受的 O20 组件 fixture，不是完整 D.2 的 3 verify/87 apply 共装。
- Ruff/Pyright 0 为冻结作者/修复记录；本审查不重复执行、不把它们升级为 SQL 分支覆盖率。仅有 SQL 生产实现，无新增生产 Python 模块，未编造 SQL 覆盖率数字。

## 五个审查视角

|视角|同源判断|
|---|---|
|Architecture boundary|B1 的部署登记与恢复 scope 由部署方管理；reader 只读登记及原 Q29 观察。没有绕过 UI/Service/Host/Agent 真源、改变原业务写或把 B1 输出泄漏为 Host/消费准入。原 O44 在 Q15 CAS 前顺序未动。|
|Best practice|实际角色 OID、有效表列序列权、同事务 DDL rollback、固定 search_path/RLS、完整外键和永久撤销、RC 新语句快照与 RR 明确旧快照限制都有具体实现与真实见证。原生测试使用真实 LOGIN 而非 superuser SET ROLE 正例。|
|Optimal solution|复用冻结 reconcile 的原锁链与既有错误合同，添加窄登记/读资产比重写业务查询或扩大原权限更小。前驱澄清忠于原真实 fixture，完整 90 项共装留给其既定独立门。|
|Overengineering|未引入通用 ACL/安装框架、迁移编号、兼容收养层或 consumer 桩。两个外层事务入口共享唯一授权 helper，RC/RR 不同事务语义保留显式边界。|
|Overcoupling|原资产仅固定依赖/字节和组件契约，没有要求修改既有 writer、cohort、Host 或 provider 才可单验 B1；同样不把组件通过强行用于关闭完整业务门。当前 dayu_ 保护集和精确冻结 prosrc 是本专用 fixture 的有意边界，未来扩展须重新审查。|

## 已知 whitespace 例外

独立 `git diff --check selected-base...HEAD` 确实仍报告唯一 `SQL:468 new blank line at EOF`，并非无条件全绿。外部 controller 例外回执 `controller-B1-cosmetic-whitespace-exception.json` 实际 SHA 为 `bbad89c10437aadb2bf20068e453c9750e96893afda09a85e76459f9e2bbe769`。本审查重新评估该点：仅末尾额外空行，无执行语义；保留已审/已原生执行的 1d6b8e… SQL 精确字节合理，不构成实质性 H/M/L finding。此为一项显式 cosmetic 例外，不改写为 diff-check 无异常，也不推广到其它 whitespace 或全局 Git 配置。持有与归档该例外的 owner 为 controller。

## Open Questions

无阻碍本片 aggregate 独立判断的开放问题；开放实质 H/M/L = 0/0/0，须修复项 owner：无。是否采纳本报告并关闭最终 gate 仍由 controller 负责。

## Residual Risk

- **原验证覆盖边界，owner：B1 controller/验收负责人。** 本轮 16 项仅为新 B1 模块；确实反复调用原 issuer 的真实发行/冷读及保护断言，但未将其记为原 issuer/no-send 全部专属 suite 的另行完整回归通过。未自然发出的原 13 条错误中部分只做静态映射核对；不声称每条均原生注入。实际 Q29.state 故障注入也未执行。上述边界不改变本片已观察的 16/16 或 C1 同谓词回归范围。
- **信任根和部署边界，owner：隔离部署负责人。** bootstrap 超管可故意修改角色、guard、ACL/登记，超管不是防篡改对手；B1 固定专用单库/tenant/workspace/ledger 的合成 profile，没有真实 A1/Host 认证或跨克隆证明。未来扩大 namespace、角色或部署模型须重新冻结/审查，不得晋升当前 fixture。
- **读取语义，owner：未来 O20 consumer/Host 集成负责人。** RC 调用者必须正确结束事务释放锁；RR 旧快照不能提升为当前授权，撤销后冷读必须新连接/快照。当前 ABI 不给消费结论，也没有四写实现。
- **完整目标未就绪，owner：controller 与后续 O16/D.2、Host A2、PG 外独立原件、O20 四写、provider/C1/V9/Q32 各原负责人。** 完整 90 步原生共装、同批投资运行及首个合成闭环仍是独立未完成门。本组件结果不证明 A2、四写、C1/provider/V9 或总目标完成。原 Host peer 安全 STOP 保持，不能用本报告重试、替代或再委派该实验。

本审查到报告交付为止；不执行新测试、不改变原证据或产品、不自行作最终 gate/closeout。
