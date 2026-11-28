# Q60 原 Job 读取与锁定契约调查

## 1. 结论与边界

2026-11-25。本片只读源文件，只新增本说明；没有运行 PostgreSQL、改生产代码/SQL/测试、改旧 ACL 或重新运行已终止的全批命令。真正0010及M3真实I的接纳已由owner批准，本片不再把“0010未获批准”当阻断。

**有可设计的无旧表 ACL 扩张路线，但不能声称只加一个 definer 就能使整条原 Q60 链正常运行。**

- 最小可用的读取主体是**已有** `dayu_platform_app`：原0001/0003已经给它 IAM/Job SELECT 和必要的锁权限，它不是超级角色、没有 BYPASSRLS。新增受限 definer 由该角色所有，才能在保持旧表 ACL/RLS不变时读取 F-owner 缺少的列。这不要求 runtime 使用 bootstrap/superuser DSN，不要求新 role membership。
- F-owner 自己拥有的 read definer 不会扩权；它仍缺 Job 整行和 definition/IAM 的权限。把新函数交给 bootstrap超级 owner、BYPASSRLS audit 或新建一个被授旧表 SELECT 的 reader，都不能当作本题的无扩权解法。
- 旧 v6 lookup/issue/execute 及后继 claim helper 都有**内嵌** Job SELECT。新 helper 的提权只在其自身函数体内有效；返回 F-owner 后旧 SELECT 不会突然合法。须逐个改调用点，以新独立后继资产替换获批的非 ledger 读取/编排例程，不能只在其外套 wrapper。
- **严格“只替换非 ledger 辅助”下仍有未解除点**：`_create_o15_buy_t1_obligation_v1` 在本函数中直接读 Job definition，又写 obligation、knowledge commits/events/head。它不是纯 reader。若此函数属于冻结的 writer 集合，保持其函数体/owner/ACL不变，就无法用旁路 read helper 改掉其直接 SELECT。不得擅自把它重新归类为“辅助”。
- 007、T1 plan/obligation/confirmation 原件还包含旧 IAM/Job 的 GRANT/POLICY 增量。即便读逻辑改完，也不能整包执行这些旧权限片段。需新资产明确分离“新业务对象的原权限”和“旧父表权限补丁”，始终不执行已禁用的 `job-owner-access.sql`。

所以本片给出的是**可实现的读取原语契约＋全链所需变更清单**，不是已验收的正规运行方案。受保护 writer 集合与内嵌读取的处置仍须明确；单凭目录并集或同名函数存在不能关闭此项。

## 2. 实际可复用权限：不能把 SELECT * 与“用到的列”混淆

### 2.1 真正 F0 的 F-owner（不是诊断补丁）

`dayu/investment/storage/migrations/_f0_parent_security.py:18-30`：

| 原父表 | F-owner 已有 SELECT | 已有锁权限及 RLS |
| --- | --- | --- |
| organizations | id | UPDATE(id)；同租户策略＋restrictive lock-only |
| job_runs | id, tenant_id, idempotency_key, state, deadline_at, current_attempt_number, cancel_requested_at | UPDATE(version)；原租户策略＋FOR UPDATE restrictive USING(true) WITH CHECK(false) |
| job_attempts | id, tenant_id, job_run_id, attempt_number, state, fence, lease_token_sha256, lease_expires_at | UPDATE(version)；同上 |
| job_leases | id, tenant_id, job_run_id, attempt_id, fence, token_sha256, acquired_at, expires_at, released_at, release_reason | UPDATE(version)；同上 |
| job_definitions | 本 F0 新 owner 没有该表的额外授权 | 不能假定有 definition 的 SELECT 或 UPDATE锁权限 |

该 restrictive 策略**不是 USING(false)**，不能误称它禁止原 F-owner取行锁；它拒绝实际 UPDATE 后像。可复用既有列权限先按 Job→attempt→lease 锁定真实行，不用增加 UPDATE 列或改 lease 守卫。

但 `SELECT x.*` 仍需要全部列的 SELECT，即使之后只访问上述已授权列也不行。v6 的 a.*、l.* 也不能因“语义字段大部分已授权”就推断权限足够。

### 2.2 原 app 已有权限

- `versions/0001_platform_foundation.py:103-104,558-564`：app 为 NOLOGIN、NOSUPERUSER、NOCREATEDB、NOCREATEROLE、NOREPLICATION、NOBYPASSRLS；IAM 私有表已有 SELECT，按原 RLS/GUC隔离。无需向 F-owner追加 IAM SELECT 或 owner SELECT策略。
- `versions/0003_durable_jobs.py:648-650,674-721,811-825`：app对 Job 七表已有 SELECT/INSERT，另有精确 UPDATE列；definition为 status/updated_at/version，run/attempt/lease各有 version。可在 app身份下执行原 SELECT 与所需 FOR SHARE/FOR UPDATE，而不实际改 Job。
- F0针对 F-owner安装的 lock-only策略不应被误说成 app也无法读取。新 helper 仍须核验当前实库 app属性、原 ACL/RLS及角色成员关系没有漂移；不能因源文件曾授权就跳过实际准入。
- 新函数以 app 为 owner只复用已有能力；不要新建 role再 GRANT app给它，亦不要转移旧父表 owner。新函数的 owner、schema、EXECUTE及新增角色依赖要进入显式扩展声明。

## 3. 逐入口调查矩阵

V6路径前缀：
`../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/`。
下列行号直接来自原件，不是新拟函数。

| 入口/来源 | 原读取、锁和关键字段 | 真实凭据与绑定要求 | 无旧 ACL扩张的处理边界 |
| --- | --- | --- | --- |
| `003_auth.sql:35 _authorize_enqueue_bearer_v1` | tokens→users→organizations→user_roles→roles→role_permissions→permissions；真实clock、token/user/org active、expiry和permission | tenant UUID须等于GUC；真实 app member SESSION_USER、SET ROLE app、非super/非bypass；原43ASCII字节bearer | 新app-owned IAM读取器可复用原app SELECT/RLS；只返原actor/token/授权关系IDs、checked_at与expiry，不返token hash/raw bearer |
| `003_auth.sql:65 _authorize_request_actor_v1` | 同IAM联接，另从新shadow requests读q并核q hash、actor/token与permission | 此入口没有新raw bearer；依赖原不可变q中保存的actor/token与实时IAM，不能把request UUID本身当权限 | app没有原q表SELECT。F-owner先读/验证q，再向只读IAM helper传显式身份键；helper不自封签名receipt、不把调用方JSON当q事实 |
| `human-review-action.sql:2 _authorize_human_action_v1` | F-owner SECURITY DEFINER直接联接同组IAM表，permission_key为human_decision:record | tenant/GUC、原canonical bearer及当前actor权限；在M3链上还必须有独立真人session/challenge，不以普通bearer兜底 | 也依赖旧IAM读取能力，不能只替换v6的两个auth helper；其body被M3固定摘要，受控后继须同步显式接纳，不能静默绕过 |
| `004_requests.sql:2 lookup_request_v1` | request advisory lock后再次授权；q→Job普通SELECT，比较definition、payload、hash、fingerprint、schema、idempotency、原available/deadline | tenant/request/proposal三元版本摘要＋真实bearer；等待后重新取clock/authorization | 必须替换此非ledger lookup调用点；私有读取器按真实Job比较，不能用Service先读DTO替代同事务数据库事实 |
| `004_requests.sql:33 issue_request_v1` | Job FOR UPDATE→definition普通SELECT；核ready/attempt0/no cancel、created/available、120秒及token expiry上界、固定Job配置 | 与lookup同类bearer；显式job ID；Job payload必须绑定request/proposal，并匹配真实记录 | 新入口读取器/后继编排可保持原锁序及等待后重授权；无lease是入队阶段事实，不得假造lease参数 |
| `005_execution.sql:2 execute_request_v1` | Job→attempt→lease FOR UPDATE；q与definition；j payload/definition/fingerprint/时序；a当前attempt/state/lease expiry；l未释放 | tenant/request/job/attempt/fence＋真实raw lease token（64lowerhex，按UTF8字节SHA256），再用q持久actor/token做实时IAM授权 | 现函数直接SELECT整行，单加helper不够。须明确允许后继编排替换该读取段；原ledger核心写员及其输入字节保持不变 |
| `post-lock-buy-preflight.sql:4 _admit_execution_claim_v1` | 重复相同四父表读取与三锁顺序；先真实claim，后producer效果 | 同公开execute的raw token；所有route/q/definition字段及fresh clock重新核验 | 属于可替换的claim准入候选，不能改变fee/economic写入前复核位置 |
| `shadow-execution-late-claim.sql:3 _check_execution_claim_v1_internal` | 同原claim链；verify_raw_token=true时核hash，false时仍按真实attempt/token hash联接lease | true分支真实raw token；false只可在原已认证且持锁的私有调用图内 | 新私有读取器可分离精确分支；不能对app暴露“传false就免token”的经济执行入口 |
| `shadow-execution-late-claim.sql:59 _recheck_locked_execution_claim_v1` | 调上项五键复核，不独立执行新业务效果 | tenant/request/job/attempt/fence；**五键不是token持有证明** | 保留owner-only私有链、同物理事务及锁；不得返回可跨事务复用的“已授权”票据或GUC标志 |
| `buy-fill-t1-plan.sql:105 _plan_buy_fill_t1_v1`，读取在:205 | 精确读取active T1 definition：id/type/schema/version/max_attempts/retry/lease duration；规划obligation与T1 postings | 前驱producer已认证的真实request、effect/fill/lot/proof及tenant；计划函数本身没有新的raw lease token | 它是计划器，可研究改为调用最小definition断言/投影；不能用传入的definition DTO取代数据库校验 |
| `staged-o15-buy-t1-obligation.sql:29 _create_o15_buy_t1_obligation_v1`，读取在:77 | 真实definition全配置和status；随后:181写obligation、:213-216写knowledge commits/events/head | caller私有执行链＋原obligation/postings；tenant、continuation definition和固定T1配置必须完全相符 | **不是纯读取辅助**。如被纳入原writer冻结集，旁路helper无效；改其body或owner/ACL均须另有明确处置，不能自行实施 |
| `staged-o15-buy-t1-confirmation.sql:29 _stage_o15_confirmation_request_v1` | definition FOR SHARE→按tenant/definition/idempotency定位Job FOR SHARE；读取payload、fingerprint、schema、available/deadline及created_at | 实际SYSTEM外层已锁定的obligation与原created；SYS身份/精确membership、role=none及GUC严格校验，不是app bearer | 新app-owned SYSTEM专用只读helper可以复用app行锁权限，但不得使用app caller的普通确认兜底；仍须替换此读取辅助 |
| 同文件:293 `confirm_settlement_job_request_v1`、:405 `read_settlement_job_confirmation_v1`，经:188 `_stage_o15_gen0_readback_v1` | 新业务行原锁/receipt/identity/版本检查后调用上项；确认和重放都重核Job | SYS真实login按原:3 guard；确认p_tenant/p_obligation/generation/identity，回读p_tenant/p_job/identity。此阶段**没有**模拟执行lease token | 保留外层原guard、receipt与锁；只把父表读取换为严格SYS族helper，不能把本函数变成普通app或任意job reader |
| `006_finalizer.sql`及395原生核心写员 | 本次逐定义文本检索未见四Job表的直接FROM/JOIN/UPDATE；v6 validate/finalize核原q、effects、transaction结果 | 沿既有授权调用图，不凭缺少直接Job读取推断可绕过前驱 | 原395核心可继续保持body/owner/ACL bytes；该静态结论不是全部间接依赖或正规运行验收 |

### 别漏掉作为策略表达式出现的读取

`staged-o15-buy-t1-confirmation.sql:492-509` 的 attempt/lease restrictive策略内部又JOIN旧 Job与definition。
其前面的:473-491还追加 Job.created_at SELECT、definition UPDATE(version)及SELECT/lock策略；
`staged-o15-buy-t1-obligation.sql:245` 加definition读取策略；
`buy-fill-t1-plan.sql:4` 加status列SELECT。
这些都不是“新helper自然消掉”的依赖：正式新资产必须不执行旧权限片段，并证明保留原F0权限后各入口的显式检查足够。
不能先执行旧补丁再在提交前撤回，称为始终没有扩权。

## 4. 建议的新私有读取边界（设计候选，未PG验证）

### 4.1 身份与所有权

1. 新独立API schema由部署边界持有；新函数的执行owner为既有app。schema owner用于部署，不因此成为运行函数的superuser owner。
2. 不授app CREATE于该新schema，不新增对旧表的SELECT/UPDATE，不改原角色属性/成员边。仅给必要的F-owner调用新函数的EXECUTE及新schema USAGE，PUBLIC/audit/SYSTEM不额外开放通用读取。
3. **不能谎称app函数owner没有执行能力。** 普通app运行身份可能通过原成员关系取得owner能力；所以helper必须对app直接调用也安全：只读其本来能读的旧父表、严格tenant与相应凭据，不提供新的经济写能力。不能只靠“预计没人直接调用”保障安全。
4. 函数固定search_path=pg_catalog（所有对象全限定）、row_security=on、UTC；无动态SQL、任意table/function参数、raw token持久化、engine/session/runtime superuser登录。
5. metadata/prosrc/owner/EXECUTE/role attrs/RLS与部署pin都须核验；app能ALTER其owner函数的配置，不能只在安装时假定配置永不漂移。namespace CREATE禁止与运行前精确准入/受保护部署边界要形成真实证明，不能仅写文档。
6. 不能把“app没有原schema CREATE”直接升级为“app无法修改自己所有的函数”：还要覆盖ALTER FUNCTION SET SCHEMA、可写其它schema/临时namespace、重建/替身及并发DDL路径。如果现有部署保护不能实际拒绝这些变更，就需要显式的新对象DDL保护/可信部署契约；仅安装时hash或调用前一次hash不等于消除了竞态。此项未做PG验证，因此app-owned方案仍是候选，未证明可作为不可伪造的执行授权真源。

### 4.2 三类最小操作，不是“返回整行的通用Job getter”

- **enqueue/lookup族**：验证原canonical bearer和tenant/IAM；在指定request/job/proposal键下比较所需payload与definition字段，只返回F-owner确实需要的显式字段。保留advisory lock等待后的新授权clock。不能新增SYSTEM/Agent fallback。
- **execution族**：公开路径必须原raw lease token；Job→attempt→lease锁序及deadline/cancel/当前attempt/未释放/attempt.lease_expires_at语义不变。F-owner可先用既有已授权列取原三锁，app-owned读取器补查缺列；或由受控helper按原序取同一三锁，锁持续到同一外层事务终态。二者必须选定并实测，不能混成跨连接前后像。
- **T1 definition/SYSTEM确认族**：单独入口，只对精确T1配置和已在外层核验的obligation/receipt定位进行SELECT与必要FOR SHARE。按原SYSTEM guard逐项核验真实SESSION_USER和membership，不给app普通确认回退，不伪造执行lease。

输入使用显式参数或封闭具名类型，不用extra JSON装凭据。只返回必要投影/断言结果，绝不返回raw token/hash、任意整表、可复用授权ticket。
如果F-owner先读取原q/obligation再向helper传预期字段，这些字段只是比较实参，不是认证证明；原q hash、持久源定位、实际Job/IAM/lease必须由原调用链与helper分别复核。

### 4.3 不能直接复用的私有函数与数据能力

- app-owned helper不能直接调用已只授F-owner EXECUTE的原 `_assert_application_v1`、`_request_hash_v1`、`_request_payload_v1`、`_stage_o15_assert_system_v1` 来“借权限”。不得为方便而向app追加旧函数EXECUTE。
- 可由原F-owner外层保持原q/payload/receipt codec与guard检查；新helper独立执行其身份族的必要检查。bearer须保持原43个base64url ASCII字节SHA256，不得hash解码后的32字节（`002_codecs.sql:54-72`）。
- app在 `001_schema.sql` 没有新shadow request表SELECT；不能把新helper改成读q后再补GRANT。用F-owner原读取＋显式参数绑定，不声称helper单独认证所有业务父链。
- 既有F0的reserve/read-correlation或O01 commit/read不是通用Job资料提取器；不能为了缺列而制造ARC、提交outcome或借用返回后已消失的F-owner权限。
- Python/PostgresJobStore在app侧先读出DTO，不会修复F-owner SQL的权限，也不能把跨连接DTO当当前持锁父行。必须在同一原业务根事务内复核。

## 5. 为什么完整运行仍不能只靠“新增read definer”

### 5.1 内嵌SELECT及writer分类

新helper不会截获 `dayu_platform.job_definitions` 的已限定SQL。只要冻结的旧函数仍在F-owner身份下直接读缺权限字段，该函数仍报错。
不能通过改search_path、给旧表做同名view、改owner、角色继承、临时GRANT或caller wrapper解决。

尤其O15 obligation函数的源代码把definition检查与knowledge写入放在同一body。
必须先固定受保护writer集合与允许后继的非ledger例程清单：
- 若只冻结395核心，而明确允许这个O15业务写员作**读段等价替换**，仍需owner明确纳入后继集合，固定旧→新body与不变经济写段/codec，不得自行解释为已获批。
- 若它也冻结，则在本题不改旧ACL、不改其body/owner/ACL前提下，此路径仍BLOCKED。新helper或新RLS策略都不能无修改接管这条直接SELECT。

`m3_state_invariants.py:19-24,173` 的writer不变量实际覆盖所有非M3业务例程定义/owner/ACL，不只含“ledger”名字。
它比较的是同一已安装状态在真人动作前后不变；不能用“新基线先采样再相等”证明原发布writer在正式化中没有被改写。

### 5.2 不是可随意替换helpers而不改部署治理

`buy-combined-deployment-pin.sql:436` 已把上述O15 writer的descriptor固定进依赖集；
:578-603对公开execute有精确owner/ACL/config/body准入，再按原封存old_call→new_call替换并核新body SHA。
因此不能说原公开execute从未被后继改过，也不能认为新增一个helper后原descriptor会自动允许它。
新独立治理资产须声明确切后继及新的非ledger依赖descriptor，保留原核心writer字节；不得跳过、注释或放宽原pin校验来装通。

### 5.3 IAM与旧Job补丁是两组问题

v6 `007_grants.sql:3-16` 直接给F-owner追加旧organizations/IAM列SELECT与新SELECT策略。
这与已禁用的 `job-owner-access.sql` 不同，但同样涉及旧表。
若“不放宽既有ACL”涵盖旧IAM，则原003授权函数也必须走受限app-owned IAM读取路线；
不能解决Job后仍悄装007的IAM权限补丁。新业务schema/表/函数自身的原必要权限与这些旧父表权限要分开纳管。

### 5.4 真人authorizer不是更换003即可自动修复

`human-review-action.sql:2-30` 的 `_authorize_human_action_v1` 自身就以F-owner直接查IAM，
并非调用003的enqueue/request authorizer。它只复用原application断言与bearer codec。
M3 `human_session_migrations/schema.py:158-180` 还核其原owner/配置/EXECUTE集合及正文SHA256
`62d19ee5c0d8bf306e85d013376062d4ca47dbdcf419e36aa0b9ffc866f86c82`。
所以保留原IAM ACL时，换一个app-owned helper不使旧authorizer的SELECT获得权限；
将其读段改为新helper调用也会改变上述固定body，需要独立获批的受控后继及M3精确pin接纳。
这里没有建议改旧ACK核心writer、改固定staged/PREAL字节或放松真人会话证明；此项只是完整链必须处理的另一处内嵌父链读取。

## 6. 最小落地偏序与验收门槛

1. 固定旧ACL/RLS/owner基线、真正F0/I与app角色身份；列明所有实际内嵌Job/IAM读取、策略和冻结writer集合。
2. 声明新私有app-owned读取资产/精确schema与EXECUTE；选定三类身份族与原锁序；既有Job/IAM/lease/ARC ACL/RLS/guard完全不变。
3. 仅替换明确允许的非ledger auth/lookup/issue/claim/definition/confirmation读取或编排段；保留原核心经济writer与codec bytes。对O15写员的争议不明时在此停，不绕过。
4. 不执行旧007中的旧IAM增权、Job补丁或O15旧父表GRANT/POLICY片段；在新根事务中安装独立治理资产并读回exact ACL/role依赖/函数descriptor。
5. 真实PG至少验证：真实app登录首入队/lookup/执行及SYS确认；错误tenant/bearer/raw lease/attempt/fence、撤销/过期/取消/截止、续约只看attempt expiry；等待锁后fresh clock；五键私有复核不能独立发起经济写。
6. 验证新helper在直接app调用、错误SYSTEM membership、普通bearer冒充SYS、临时schema/路径、函数owner/config/body/EXECUTE漂移时均fail closed；无需且不得superuser runtime。
7. 权限前后比较必须覆盖旧table/column ACL、策略、所有者、role memberships、lease/ARC守卫身份/正文；所有新增EXECUTE只属于新资产。原395及明确冻结writers/收益风险成本证据不变，不仅断言行数。
8. 真实Q60发布与43项E2E最终必须经正式安装入口，不用诊断parentdelta、不把新helper的静态可行性等同正式验收。

## 7. 只读来源身份

本片固定23份关键原件，下面摘要仅固定调查依据，不是新生产安装pin。
原395逐函数定义静态检索计395个CREATE FUNCTION，未发现四Job表的直接FROM/JOIN/UPDATE/LOCK TABLE读取；
这不等于证明整个间接业务闭包没有Job依赖。

| 原件 | 字节 | SHA256 |
| --- | ---: | --- |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql` | 5813 | `fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/002_codecs.sql` | 4826 | `5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/003_auth.sql` | 5723 | `85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/004_requests.sql` | 7234 | `dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/005_execution.sql` | 12052 | `bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/006_finalizer.sql` | 6952 | `38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36` |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/007_grants.sql` | 9237 | `5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963` |
| `../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql` | 3434331 | `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` |
| `docs/plans/shadow-execution-owner-20261114/job-owner-access.sql` | 4486 | `bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65` |
| `docs/plans/shadow-execution-owner-20261114/post-lock-buy-preflight.sql` | 7696 | `4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d` |
| `docs/plans/shadow-execution-owner-20261114/shadow-execution-late-claim.sql` | 8479 | `8eafe607e420617552c5ac29aa2b8c4105758af837cce7b5043e71474b86686d` |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-t1-plan.sql` | 26235 | `a83800229893086a2941f59d9424f9f09effa59492241d5cc6abdd886fe317f2` |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql` | 18701 | `27489b14d093fcb3b4e5b7ee8bb487312927c8ecc560c2f5ba35b3d666f97482` |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-confirmation.sql` | 33210 | `4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6` |
| `docs/plans/shadow-execution-owner-20261114/buy-combined-deployment-pin.sql` | 78601 | `e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989` |
| `dayu/investment/storage/migrations/_f0_parent_security.py` | 17617 | `95f386fe903048c56b4487da5b47620d4547a7057e5000137bce573897326204` |
| `dayu/investment/storage/migrations/_f0_correlation_v2_sql.py` | 141326 | `316537fd61d07230b96acc479e5ac7fdd4104a14c7ffeab913679781e7ee1bbf` |
| `dayu/investment/storage/migrations/_f0_outcome_v1_sql.py` | 54262 | `1e5e69361492e2f4ef2b492c37f9bcf235a3366a1bbf738750c3fc267ecc2cbf` |
| `dayu/investment/storage/migrations/versions/0001_platform_foundation.py` | 30839 | `9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518` |
| `dayu/investment/storage/migrations/versions/0003_durable_jobs.py` | 36049 | `08c46c705f3cfe019ee69c50685f1935301a1dd6a09c9f853b01ae667b4b32b0` |

真人授权补充来源：

| 原件 | 字节 | SHA256 |
| --- | ---: | --- |
| `docs/plans/shadow-execution-owner-20261114/human-review-action.sql` | 10624 | `dc00df06182efdb767cd6b145a29d055a8f0ae7b1381a26a8b0819ff52d860e7` |
| `docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql` | 11569 | `c7b510e5a48e8efb9ad4b727ba78de7df68d621f2e8508f9f21c255b47d300fe` |
| `dayu/investment/storage/human_session_migrations/schema.py` | 27284 | `dca4a73ff168c25f3b733094348e21badf7859999e19b6d36cd1e9d9999840cc` |

## 8. 最终判定

**原Job/IAM缺列读取本身有不改旧表ACL的候选主体（既有app），不必借superuser；但“仅新增helper＋替换纯非ledger辅助”尚不足以证明整条Q60可运行。**
至少必须明确O15内嵌读取writer的保护边界、允许替换的公开非ledger编排与部署descriptor后继、旧IAM权限片段的排除和替代，以及M3固定真人authorizer的受控后继。
在这些没有被明确治理并真实PG验证前，状态为 `PARENT_READ_ROUTE_CONDITIONAL / FROZEN_INLINE_READ_BLOCKED`，不是已实现或已验收。

本片没有执行PG、测试或生产SQL；未修改任何原件或已有测试。没有为通过而改变权限，也没有把函数归bootstrap所有视作安全证明。

