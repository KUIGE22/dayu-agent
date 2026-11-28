# B1 typed reserve v2 上游实施计划草案

首关目标是在显式准入的隔离 F0 profile 上，以原受限 app 登录验证实际 `JobService.reserve_agent_run_correlation → PostgresJobStore.reserve_agent_run_correlation → reserve_agent_run_correlation_v2`，并保留通用旧 profile 的既有 API/行为。本单元仅证明 PRIMARY correlation 保留与持久回读。完整 F0 运行时启用、G2 授权、另外三条 B1 迁移、O19/O20 bind、Host、Worker、provider 和部署均有各自的准入。

## 冻结输入

工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O20-Issuance-R3-worktree-20261119` 干净，HEAD `d04bbc23044ad2c3a214580c667205be15bd634c`，tree `c447bc2b7ee4f8b8a6af207f999e51d0b942f6ad`。以下路径相对此工作树，SHA-256 固定当前磁盘输入。

| 文件 | SHA-256 | 证据范围 |
| --- | --- | --- |
| `/Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md` | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` | §§6.1/6.2/6.5 与 L314/L494 原授权及顺序 |
| `dayu/services/startup_preparation.py` | `f0676f10ef19b27abc18e632b39124a2f2c87dcbc46e608ee88b14da4b3f35ce` | L585 probe，L648–689 preparation，L734 唯一普通 Store 装配 |
| `dayu/services/job_service.py` | `b5096943ade8216f82d111fb3e03bf474a04cbf13446626f4b4db1900a078a49` | L1460 reserve 委托，L1492 旧 authorize，终态恢复 |
| `dayu/investment/config.py` | `1f876574374e8d196be416fe07e759ba5c45bcb9be0d3f939dea1302e1b53747` | L60 deployment/queue profile |
| `dayu/investment/domain/jobs.py` | `bbd49ae86cdd115e20604af9df07b79cc329981aee1d274f14facdafc0045638` | L1636 旧公开 12 字段，L2418 AuthorizedAgentRunV1 |
| `dayu/investment/storage/postgres_jobs.py` | `95972f934d2686b4fade21ec408e4b424afb19ed0cbe95457174ebffe6da3104` | L809 owning session/root，L2467 legacy reserve，L2841 legacy authorize |
| `dayu/investment/storage/protocols.py` | `1d17960abf3ffd92026d2c0eb2b9e2d5388f44b8275955bc8ab9c5ba364c9566` | L544 公开 reserve 契约 |
| `dayu/investment/storage/migrations/_f0_correlation_v2.py` | `5f6d416c88f834359071b2fa7baa0b65da888f8b0a92fe90ce0da3e585c13a35` | 合法 B1 目录和精确签名 witness |
| `dayu/investment/storage/migrations/_f0_correlation_v2_sql.py` | `316537fd61d07230b96acc479e5ac7fdd4104a14c7ffeab913679781e7ee1bbf` | 唯一已核 lower body、列、错误、锁与 ACL |
| `dayu/investment/storage/migrations/_f0_installed_receipt.py` | `3bb62b3501be2ec3efd034eead610a351cbc1780be242909ff30d091c7e0a367` | 迁移锁和已绑定安装前像的目录回读 |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-research-owner-coinstall.sql` | `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa` | 合成研究精确 descriptor/owner 可见性 |
| `tests/application/test_job_service.py` | `7e1344a8ad6bb9ae5b626603361e81d9362a31a2ad346fa144a2a6c0321f7a89` | 原公开 Service/Store 委托及治理约束 |
| `tests/integration/investment/test_postgres_jobs.py` | `750fdefa5100a947a2299504a5a3f2bc5ac95f64ab75aeb50b324a0cf57a7a69` | 旧 reserve/authorize/重启/竞争证据 |
| `tests/integration/investment/test_b0_f0_correlation_v2.py` | `778047e9d24af66f05ce61ea4a6d671ae4dac2b3433bb363a0d58308901d0760` | 实际 app 四函数、26+3、目录 ACL |
| `tests/integration/investment/test_b0_staged_o20_issue_send_authority.py` | `d1d89eecda48fdc8c8e93eddfa3e81ad378164eaada231b138890d473f936b86` | R3 raw reserve 42501、同一 app 角色、真实 COMMIT 丢确认 |

## 只在可信启动点选择实现

普通 `JobService` 目前直接委托传统 Store，旧方法按 live lease 检查后直接 INSERT ARC，并追加 `correlation_reserved` Job event。F0 已撤销 raw DML，R3 在同一合成 coinstall 上明确得到 `42501`。直接执行 lower V2 的原生测试已经证明例程行为，尚未贯通原 Service→Store。普通启动 probe 仅做连通、app 组成员与 non-superuser/NOBYPASSRLS 检查，现有 profile 只有 development/production/integration。迁移证据回读依赖 migration lock、受信 B/F/E/I 前像和 endpoint，不能作为现用普通 app 启动 API。

建议保留公开方法和 12 字段返回，为同一 `PostgresJobStore` 在构造期固定一个私有 reserve 实现。默认的旧 schema 调用者继续使用原方法与原 event 语义。V2 仅接受显式 opt-in 且由可信启动/组合根签发的已核准入值，绑定同一 engine/数据库物理身份、预期 revision 或严格隔离等价物、已冻结 B1 函数/列/权限、app 登录角色和来源。原 `_PlatformPreparation` 持有该值并传给唯一 Store。启用 V2 的声明缺失验证、身份漂移、错 factory/Engine 或角色时，应在公开 Service 建立前失败。隔离第一关可由专用独立检查器在所有新测试 fixture 安装后、app 服务构造前验证同一实际目录并封闭数据库生命周期，走上述唯一装配接缝。这样可以验收真实公开 Service 方法，同时不把隔离 profile 当成已获准普通生产启用。

一次 reserve 在同一 Store 实例只能走一条分支。旧环境不得因为数据库碰巧存在某函数而切为 V2。V2 调用拒绝时不得试旧 INSERT。启动验证不通过时不得发布 legacy 服务覆盖声明的 V2。请求参数、连接字符串片段、队列 profile、`research_system_engine` 和运行中函数缺失、SQLSTATE 42501 等均不可作选择信号。精确受信签发接口、库身份绑定及运行期变更/退出策略尚未冻结。普通完整 F0 服务须在未接通的旧 authorize、read/append/reconcile/governance 路径有经审的阻断或完整迁移后才发布。隔离验收仅暴露受控 reserve 测试入口，任何普通激活或经旧路径取得 START 的证明均应失败。

## V2 owning 路径与闭合结果

1. 原 Service 只委托 Store 一次。V2 分支对 exact scope/tenant、保留的原 `JobLeaseHandle`、同租户、UUID/fence 范围和 token 做原身份校验。绑定参数为 tenant/job/attempt UUID、正 bigint fence 和小写 64 hex token SHA-256。raw token 留在调用者进程内，沿用 `_hash_token`，日志/SQL 参数仅用摘要。复用 `_session(scope, require_owned_transaction=True)`，拒绝外部事务、connection-bound Session 和 autocommit。用原 `SET LOCAL ROLE dayu_platform_app`、SET LOCAL tenant 和 organizations `FOR KEY SHARE` 建根前缀。单次 SELECT 固定 `dayu_platform.reserve_agent_run_correlation_v2(uuid,uuid,uuid,bigint,text)`，无函数探测、应用预读或私有连接。
2. Lower body 保持原锁顺序 root→Job→当前 attempt→历史 attempts→leases→完整 ARC 历史。精确历史返回分支在 fresh 检查前，仍需原 retained attempt/fence/token 摘要。Fresh 才检查唯一 active/history 空、当前 leased、未释放原 lease、取消状态、当前可续 attempt expiry 和 Job deadline。原子取得 PG `transaction_timestamp()` 与 post-lock `clock_timestamp()`，后者判断期限。不能拿 immutable `job_leases.expires_at` 当续期后时限，或拿 Python 时间/预锁快照决定 freshness。
3. 在提交前校验恰好一行、严格 29 列、租户/Job/原 attempt/fence/token、derived run、所有后缀、UTC 时间和原 slot 指纹。26 列顺序取自原测试 `_COLUMNS`，固定为 `id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint`。末三列为 `result_kind,transaction_now,database_now`。私有 typed 投影保留完整分支事实，公开返回继续是原 `AgentRunCorrelation`，只表示保留事实。仅验证既有规范，不另立 slot encoder 或更改 SQL/DDL。
4. `CREATED` 的行必须是原 v1、reserved/UNISSUED、active、start0、空 observation 和空 issued 后缀，`created_at=updated_at=transaction_now`，两种 PG 时钟非空 aware UTC 且 `transaction_now <= database_now`。唯一写入 ARC。不得为复刻 legacy 另写 Job event、提前分配本地 UUID 或扩张 owner。 `EXACT_REPLAY` 的两种时间必须同时 NULL，返回原持久行，包括合法 stale/terminal/失活及晚于原 attempt 的历史。它不制造时钟/事件/新 slot，不推成 fresh authorization。历史分支的持久行可含后续有效状态，按冻结 B1 合法分支核对，不能一概要求 fresh NULL 后缀或 active。
5. 唯一 owning Session 在完整校验后提交并关闭，再交付公开返回。错误校验回滚，未知 COMMIT 只报告经净化的仓储失败；无 SQL/角色绕过和自动重试。原进程只有在仍持相同 scope、lease、原 request 时才能发起新的明确回读调用。该调用成功也仅确认原 ARC。重启无法由 correlation UUID、旧 issued/created 时间或公开值恢复 raw token，不存在 tokenless reserve/授权。观测和终态恢复接口保持其现有独立职权。

## 关闭项与验收

- 独立复审应核准 startup 证据生产者/类型/权限、生命周期和绑定字段，逐项确认当前 F0 安装回执与隔离目录等价物的使用边界。闭合 mapper 必须先定稿，按适用的确切 Psycopg `diag.message_primary` 与 SQLSTATE 映射 `JOB_LEASE_LOST`、`JOB_STATE_CONFLICT`、`JOB_DEADLINE_EXCEEDED`、形状/谱系/占槽等错误。确定 `JOB_NOT_FOUND`/tenant mismatch 与旧接口的外部不可区分约束。未登记 PG 错误、未知判别、缺/多列、非布尔/哈希/时间/身份漂移均返回稳定的净化异常。不得借映射兜底触发另一实现。
- G2 first-slot producer 仍独立未闭合。设计的 `AuthorizedAgentRunV1` 还需要确切原/当前 attempt、受信 deadline、授权决定 hash、固定 30 秒 margin、overflow-safe timeout 和 start0。该 V2 ABI 没有返回 deadline。不得在本关把 CREATED 或后续原 row 当作 AuthorizationDecision，也不得从旧行补算 PG_now、给历史分支造时钟、用旧 authorize 借道启动。后续如有真实新授权，需另冻 evidence 和 G2 入口并独立验收。
- 隔离原 PG 验收走 R3 原安装顺序及真实 app Service→Store，不以 raw fixture SELECT 代替。原 `fixture_research_primary / fixture.research-primary / 1 / (1,1,1,300)` 真 enqueue/claim。明确验证 TRUSTED V2、已知 legacy、错 witness/库/角色和 presence-only/probe 禁路。逐请求计数 mapper/lower SELECT/commit，读回 `pg_proc` owner/security 配置、capabilities、固定 OID/函数体/ACL/原 FORCE RLS。app 原 raw DML 与 AUDIT/SYSTEM/PUBLIC 新函数 EXECUTE 均被正确拒绝，保留原 AUDIT SELECT。旧通用 fixture 状态、Job event/row version/返回及异常继续通过。
- 在独立 RR READ ONLY 观察连接比对 26 列和 Job/attempt/lease/event/receipt/其他租户全关系。Fresh 和 exact replay 比对所有 29 列与公开 projection，证明成功只插一条 ARC。真实 COMMIT 后关闭物理 psycopg backend 并丢 ACK，在新 backend 用同原凭据回读存量，无新增且 NULL clocks。独立并发 backend 通过 `pg_blocking_pids` 和目标 OID 证明真实等待，分别阻挡至 lease/deadline 越界，再匹配 fresh 的精确错误。并发同 key 只一次创建；检验 cancel、跨 tenant、错 Job/attempt/token/fence、活 slot 归历史和后续 attempt 边界。至少一个实证测试用另一尝试或真实过期下原完整 retained handle 得到历史 EXACT_REPLAY，同场景无原凭据只有拒绝或已有独立观测，完整状态不变。
- 使用仅合成数据的 R3 B1 profile 和单独证明账本，复用原真实 driver commit 注入，记录独立进程/PID、锁坐标、错误、case selector、范围、各源码与回执摘要。以 `git diff --check`、修改路径 Ruff/Pyright、既有 application/legacy/native 选定用例和独立 plan/code review 作为后续验收。若 profile 仍无批准的可信入口、公开行为与分支 ABI 未决、旧 authorize 可触发 START、发现迁移/ACL 需改变或任何开放 H/M/L 非零，则停在独立只读计划复审，正式 F0 不进入启用。

# B1 隔离试点准入修订

基线为同目录原计划 SHA-256 `236daf3cd34bc2e25b6e56ef412f60ca0201afa05e3e068d8285543a1c7910ab`，R3 HEAD `d04bbc23044ad2c3a214580c667205be15bd634c`、tree `c447bc2b7ee4f8b8a6af207f999e51d0b942f6ad`。本修订只裁决合成试点 H1/H2/M1，独立复审通过后才实现。保留原迁移和已验收 R3 源码的冻结范围，普通启动及正式 F0 启用不在本关。

## H1 · 受控来源与生命周期

试点唯一组合入口放在新原生测试 `tests/integration/investment/test_b0_b1_typed_reserve_pilot.py` 的私有上下文。它拥有 `test_b0_shadow_execution_v6_boundary.py::_shadow_v6_database` 的独占新建 PG16.14 资源至清理结束（该文件 SHA-256 `8268fc168917965ca87735390c7837f805075eeaf25f05f4751e3b92766d9980`）。使用已钉 R3 候选与 `_install_predecessors` 安装顺序。新上下文接管该 fixture 当次创建的 admin/app Engine 对，没有外部 Engine/DSN、库名、profile 字符串、白名单或开关输入。测试数据只走 owner 装配上游及原 app enqueue/claim。只给原 `JobService` 封存一个原 `fixture_research_primary` descriptor，无 execution handler、pending source 或 publisher，Host reader 仅为调用即失败的观测陷阱。无 Worker、治理或 Host 进程。除测试组合入口外，普通 startup、CLI、环境配置和包导出均没有此试点接缝。

新内部模块 `dayu/investment/storage/_b1_reserve_pilot.py` 独占已验证准入值的签发与撤销，提供只可在此上下文用的私有上下文签发函数和 frozen slots witness。签发前读取同一实际新库，旧 migration-lock witness 原封不动。独立核验以已冻结 B1 SQL 的预期列序、类型和原 DDL/ACL/策略正文为基准，比较 `pg_get_functiondef`、owner、VOLATILE、PARALLEL UNSAFE、SECURITY DEFINER、`search_path`、`row_security`、实际 regprocedure/OID、26 列及 FK/UQ、FORCE RLS 与 coinstall 只锁列/角色授权。函数比较参照原 `_f0_correlation_v2.py::_FUNCTIONS/_FUNCTION_CATALOG` 的精确参数、返回值、名称/模式、正文摘要与 ACL 断言。reserve 正文摘要为 `3c3beb551fd3babafb584fd6214a13fe3bb46f448410327d8bb80231ad0d13f3`，摘要按该目录查询原定义计算。保存四个 B1 函数、表、策略及 role OID 与实际核对摘要。核对来源来自原固定工件及独立审查通过的 coinstall 预期目录，禁止用正在测试的库自己生成期待值。试点工件若缺少可重算的预期目录投影，则停止签发，不得改用 presence-only 检查。

只读验明项目创建的 cluster system identifier（管理连接）、database OID/name、随机本次资源身份、app Engine 对象与同范围 app session factory、实际 app 登录及有效角色 OID。app 是原 fixture 发出的 `LOGIN NOINHERIT NOBYPASSRLS NOSUPERUSER`，仅 app membership 为 `INHERIT FALSE, SET TRUE, ADMIN FALSE`，没有 AUDIT/SYSTEM/owner/管理切换权。管理连接完成安装和核验，不能进运行时 Store。签发函数只接该受控资源上下文，在同一词法范围内用自有 Engine 构造 session factory 并返回精确私有 witness 和 Store；调用者不能带来 factory 或任选旧 witness。运行分支在创建 Session 前检查精确类型、当次私有签发标记、未关闭、同 Engine/factory 与受控生命周期。物理重连只允许原 fixture 绑定的 endpoint，并在任何 lower SQL 前复核同一数据库身份及 app 角色。上下文退出先撤销资格再 dispose/drop，同进程旧 witness、错 Engine、role 修改或资源重建均失败。任意同进程 Python/DB 管理者超越 owner 运行边界不属于试点授权。本关用此限制证明普通方法在可信启动后可用，不让普通 profile 选择者自行认证任意数据库。

## H2 · 真实方法与预 SQL 封口

实现路径固定为 `dayu/services/job_service.py` 原公开 reserve 委托 → `dayu/investment/storage/postgres_jobs.py::PostgresJobStore.reserve_agent_run_correlation` 中私有 V2 owning 分支 → 一条原 lower SELECT。Store 复用 `_session(require_owned_transaction=True)` 和原 root/tenant 前缀。无试点证据时完全走旧实现。测试组合只负责资源来源、实际目录验证和观测，严禁复制另一套 adapter、直接调用 lower 来冒充验收、补写旧 Job event 或改 B1 SQL。这两段实际仓储代码只由项目 storage owner 修改和评审。

试点 Store 只准 `enqueue`、`claim` 和 `reserve_agent_run_correlation`。在这三个实际方法使用的私有 Session 打开入口传递固定枚举动作，`_session` 未接收准入动作时先拒绝，尚未取 session factory。单独封住 L1107 的直接 factory 路径 `get_by_idempotency_key`。其余方法均在试点前置拒绝为净化的 `JobRepositoryFailureError`，尤其 `authorize_agent_run_start`、`get_agent_run_correlation`、`list_expired_agent_run_correlations`、`list_governable_agent_runs`、`reconcile_agent_run_terminal`、`recover_agent_run_after_no_host`、`recover`、`issue_bound_agent_send_authority` 和 outcome commit/read。用反射闭合 Store 的 public DB 入口，测试每个未准入入口 session/SQL=0，Service 的 reconcile/recover/govern/issue 也要实测 Host reader/canceller、runtime/provider 陷阱均为零。Service 不注册执行 handler，已构造的 JobService 不交给普通 composition、Scheduler 或 Worker，旧 START 只能留在既有 legacy runtime。验明 read/append/reconcile lower ACL 沿用现状，试点仅冻结自身消费。G2 后续独立验收。

## M1 · 公开错误与复审条件

按精确 SQLSTATE `P0001` 及完整大写 `diag.message_primary` 匹配以下分组。 `JOB_NOT_FOUND|JOB_LEASE_LOST` → `JobLeaseLostError`，保持旧 missing-Job reserve 行为。 `JOB_STATE_CONFLICT` → `JobStateConflictError`。 `JOB_DEADLINE_EXCEEDED` → `JobDeadlineExceededError`。 `AGENT_CORRELATION_INPUT_INVALID|AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID|AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS|AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY|AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND|AGENT_CORRELATION_CAS_MISMATCH|AGENT_CORRELATION_OBSERVATION_CONFLICT|AGENT_CORRELATION_VERSION_EXHAUSTED` → `JobCorrelationInvariantError`。 `AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH|JOB_REPOSITORY_FAILURE`、其余 SQLSTATE/primary、driver/连接/提交未知、异常返回行或缺失诊断 → `JobRepositoryFailureError`。提交未知与正常失败对外相同且无自动重试。前置多态/形状异常通过原 scope 校验或 `JobInputError` 拒绝，不可尝试强制转换；形状合法但租户与 scope 不一致的 handle 直接 `JobLeaseLostError`，session/SQL=0。对外 `from None`，不传播 PG detail/hint、令牌/连接详情或原异常。保留 lower 当前的净化政策，不能假设 40001 或 40P01 会穿出原 SQL。

独立复审逐项重核原 15 枚 pin、新 fixture pin、父路径唯一性、签发与撤销、闭合错误和已否决的入口。在新的隔离真实 app 对同一 JobService 验证 enqueue/claim、CREATED 26+3、独立真实 COMMIT 丢 ACK、同原句柄历史 EXACT_REPLAY 双 NULL clocks、跨锁时钟/tenant/cancel，以及 scope/权限/证据漂移未认证失败。实际目录可用、预期目录比较完整且 H/M/L 为 0/0/0 后，才允许限定路径的试点实现。任何可直接走普通 START 或可由操作者提供任意库的发现即停止。源码、迁移、ACL 和普通 startup 均未在计划阶段修改。

# B1 隔离试点的物理后端核验补充

冻结工作树为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-B1-Typed-Reserve-worktree-20261119`，干净 HEAD `d04bbc23044ad2c3a214580c667205be15bd634c`、tree `c447bc2b7ee4f8b8a6af207f999e51d0b942f6ad`。只替换前稿 H1 中不够具体的 issuer/checker 与物理重连核验。原计划 SHA-256 `236daf3cd34bc2e25b6e56ef412f60ca0201afa05e3e068d8285543a1c7910ab`，原修订 SHA-256 `5d7f8817dc2cd16bd603420cdbf17d0de7bf664b561dbd3820cac4bdbef4b79c`，H2 三动作白名单和 M1 维持。独立复审通过后才能实施。

## 来源、所有权和允许路径

- 新模块 `dayu/investment/storage/_b1_reserve_pilot.py` 只拥有私有 frozen slots 准入值与窄验证协议。准入值绑定精确 app Engine、session factory、预期数据库/角色/目录签发身份、资源 scope 和当前单次世代。私有验证协议只接收调用者本次 `sqlalchemy.Connection` 并完成验证或抛净化失败，不返回特权连接、admin Engine、凭据或可复用 proof。Store 使用前验证 private exact 类型、当前活跃 scope/世代、同 Engine/factory。一般请求、配置、环境、DSN 或用户提供 Engine 都不能签发。
- `dayu/investment/storage/postgres_jobs.py` 是唯一实际 session/下层 reserve 消费者。在 app role 与 owning Session 成立后、`_set_tenant_local` 和 organizations `FOR KEY SHARE` 之前，取已经 `session.connection()` 的同一个 `Connection` 调验证协议，验证成功后继续用它走根锁及一次 B1 SELECT。准入白名单中的 enqueue、claim、reserve 每个根事务都重新核验当次实际 checkout。验证过程不得 checkout 一条旁路 app 连接。公开 Service 委托不修改。
- `tests/integration/investment/test_b0_b1_typed_reserve_pilot.py` 是本关唯一 issuer/checker 与装配者。外层拥有原 `_shadow_v6_database` 创建的隔离 PG16.14 及两 Engine，再按原 R3 安装，并保持 owner-only 资源 scope 活跃。该测试签发私有值并持有可信 admin 观察能力。实际 app 在同一真实 JobService 执行，没有 fake Store 或 fake 下层。产品 Store 只知道实际 Connection 和验证协议，不能导入测试、签发器/观察实现或 migration proof，不获得任何 admin 通道。将来的正式 F0 attestor 要独立批准和实现，本关不接普通 startup、命令行或运行时 profile。
- 新增或修改范围仅上述两份 storage 源与新测试。原 fixture、B1 SQL、迁移、ACL、公开 Service/Store ABI、普通启动不改。旧 profile 没有该值且不执行核验。

## 每次实际 checkout 的同后端见证

1. 签发时在 fixture 可信 admin Engine 记录真实 `(pg_catalog.pg_control_system()).system_identifier::text`、项目创建的资源 id/世代、`current_database()` 和 `pg_database.oid`、受限 app login 与 effective app 角色的名称和 OID、PG 版本及完整预期目录比对。禁止把数据库名、端口、DSN 相等、相同 Engine 对象或角色名孤立视为数据库身份证明。未核验的目录或不活跃世代不得构造准入。
2. 在 Store 已 checkout 且 `SET LOCAL ROLE dayu_platform_app` 后，从同一持有的 app Connection 查询 `pg_backend_pid()`、`pg_database.oid` 与 `current_database()`、`session_user`、`current_user` 的原生角色 OID及对应名称、`pg_stat_activity.backend_start`（按自身 PID 唯一行）和 `current_setting('application_name')` 原值。核对精确类型、一个 client backend、自身 login/effective role 和当前已批准库标量。用调用内全新的 `secrets.token_hex(16)` 生成 `dayu-b1-` 加 32 小写 hex 的 ASCII 值，固定 40 字节，通过绑定参数执行 `pg_catalog.set_config('application_name', :challenge, true)` 并检查返回相等。挑战仅为此次活动观测的随机绑定，作为公开可见的标签使用。
3. App Connection 及其事务继续持有，不能 commit/rollback/退池。Checker 从 fixture 可信 admin Engine 打开独立观察连接，在新 `READ COMMITTED READ ONLY` 事务调用 `pg_catalog.pg_stat_clear_snapshot()`，从当次新快照按参数化谓词读 `pg_catalog.pg_stat_activity`。同一观察事务复核 admin 的实际 system identifier、database OID/name 和 fixture 当前活跃世代。必须恰一条 `backend_type='client backend'` 行，同时满足 `pid`、`backend_start`、`usesysid`/login 名、`datid`/dbname 和 `application_name` 对应上一步的 app 观察与当前挑战，且 observer/app PID 不同。effective role 单独由实际 app Connection 的 `current_user` 和角色 OID 证实，观察行的 `usesysid` 是登录主体。观察结束即关闭 observer，等值比较前不复用其他观察事务/PG 统计快照。
4. 同一 app Connection 以参数化 `set_config('application_name', :prior_name, true)` 恢复精确原值并读回；复核相同 backend PID、活动事务与资源世代，再进行租户前缀和原业务 SQL。任一无行、额外行、时钟/角色/nonce/库/世代不符，observer 超时、断线或恢复失败，均用原 owning rollback/close 处理，`JobRepositoryFailureError from None`，租户设置/组织根锁/lower 调用全为 0。身份观察 SQL 是失败前允许的唯一 SQL 范围（连同原 `SET LOCAL ROLE`）。不降级、不重试、不开始第二业务事务。回滚负责还原事务局部名字，坏连接关闭。证据过期或 fixture 退出时先撤销再 dispose/drop，后续调用在 session factory 前拒绝。

## 预期目录和验收

冻结输入除两份原文 pin 外，`test_b0_shadow_execution_v6_boundary.py` 为 `8268fc168917965ca87735390c7837f805075eeaf25f05f4751e3b92766d9980`，`_f0_correlation_v2.py` 为 `5f6d416c88f834359071b2fa7baa0b65da888f8b0a92fe90ce0da3e585c13a35`，`_f0_correlation_v2_sql.py` 为 `316537fd61d07230b96acc479e5ac7fdd4104a14c7ffeab913679781e7ee1bbf`，`staged-o15-research-owner-coinstall.sql` 为 `6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa`。原 `_migration_authority_carrier.py`（`2890881b997b16e84ff41a2ece1c0f4d32da59b3993bbc4c2dffd083979aec39`）证明原生 carrier 使用 system identifier/database OID/role OID，本试点不调用其 migration 锁、写事务或 privileged API。

预期函数目录采用既有 `_FUNCTIONS/_FUNCTION_CATALOG` 的四个冻结签名、参数名/模式、返回和正文，reserve 正文 SHA-256 为 `3c3beb551fd3babafb584fd6214a13fe3bb46f448410327d8bb80231ad0d13f3`，按原查询的 `prosrc` SHA-256 核算，另比较原 `pg_proc` 属性和 EXECUTE 集合。26 列、FK/UQ、FORCE RLS、restrictive lock-only 以及合成研究角色谓词的预期值来自上述固定 DDL 与 coinstall 源，经独立复审锁定比较投影。签发时把实际非零 OID 绑定作该世代的实例身份，禁止使用当前库自制目录期待值。无任何新 GRANT。只有 fixture 已有 admin 执行 `pg_control_system/pg_stat_activity` 观察。

- 主正例用真实 app Service enqueue/claim/reserve，观测同一真实 psycopg driver backend、challenge 和原名称恢复，证明先核验再根锁/调用 lower。真实 COMMIT 后关闭原 backend 并丢 ACK，新的物理 backend 用相同原句柄、同世代和新挑战重新通过，完整 EXACT_REPLAY，两个时钟 NULL。
- 必做错误接线用两套隔离的真实 PG16.14。保持获准 Engine 对象、session factory、scope 和 generation 不变，在真实 checkout 路径将下一条 app 物理连接换到另一 postmaster；原可信 admin Engine 保持。让第二库的 app 侧有效角色、库名及 OID/结果形状足以走到观察步骤，用独立真实快照证明原 checker 看不到 exact PID/start/login/dat/nonce 行。另加 app 在原库而 observer 指向另一 postmaster 的 system identifier 反例。失败证据要显示 checkout 实际发生、身份检查执行到指定点、随后真实 rollback/close，以应用 statement 计数证明无业务 SQL，无持久行差异及无连接名字泄漏。注入方式仅在测试可达，Store 实现无需符号分支。补测晚到过期 witness、同 PID 不同 start、错 login/dat、陈旧 nonce 与恢复失败。若原有 fixture 无法构造观察层反例，不把更早的 shape 拒绝记成该测试 PASS。
- 独立复审复算源 pin、核对准入值能力边界、事务次序、目录比较和真实错连测试。H/M/L 归零后才准实施该试点。生产 attestor、错误继任 fallback、另外三个 B1 调用、G2 和 O19/O20 均不在此准入。

# B1 后端身份核验的角色与世代顺序

当前隔离工作树为 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-B1-Typed-Reserve-worktree-20261119`，干净 HEAD `d04bbc23044ad2c3a214580c667205be15bd634c`、tree `c447bc2b7ee4f8b8a6af207f999e51d0b942f6ad`。本文件仅修订前稿的 app 身份观测角色顺序和 postmaster 世代。保留原计划 `236daf3cd34bc2e25b6e56ef412f60ca0201afa05e3e068d8285543a1c7910ab`、H2/M1 修订 `5d7f8817dc2cd16bd603420cdbf17d0de7bf664b561dbd3820cac4bdbef4b79c` 和前次补充 `7cefb13ca5bc544b63fb445d7cbc34d4313e0e91209996e963015973ad9269e7`。

## 原生资格证据

合成 PG16.14 探针的两个正向前驱失败，原日志 `../primary-b1-backend-runner.pakAba/probe.log` 的 SHA-256 为 `418b0ba0904848b031b07f6273547cf3cf10748d8d95d50f2a95a858e87b98ef`，探针 `../primary-b1-backend-probe.RKqP1A/test_backend_identity.py` 为 `a9b62eee6eb56e7933f43dc56f83060f908fadb06066b0dd4b9e16c6c7602a1a`。原 fixture 在 app `begin` listener 切到 `dayu_platform_app`，旧顺序在该有效角色读取私有 LOGIN 自己的 `pg_stat_activity.backend_start`。独立分析确认该角色看不到 LOGIN 的受限统计字段，`backend_start` 为 NULL，可靠的 admin 端无法以时间精确匹配。原失败回执不支持正向核验通过或真正错连已执行到目标断言。

R2 已切回 LOGIN，但其身份读取仍解析 `dayu_platform` 表的 `regclass`，触发 schema USAGE 拒绝 `42501`，2 例在采样前失败。R2 原日志 `../primary-b1-backend-runner.pakAba/probe-r2.log` 的 SHA-256 为 `0c9d6c2331ffce3153dd8c1e90573bb253adbdf334a0e2c35661f2fea500c839`。

R3 将 LOGIN 查询限定为 `pg_catalog`，切回受限 app 后才解析业务目录。探针 `../primary-b1-backend-probe-r3.i8suwB/test_backend_identity.py` SHA-256 为 `9597d4d3951cd29cd7662ceed2a81f151ea35090ec24d162683806c15b2e8437`。原生回执 `../primary-b1-backend-runner.pakAba/probe-r3.log` SHA-256 为 `bc1d6683a97fa80506c48412aa83d0dc4d8c28d5e06c6be6a7ec2a4b40b19710`，记录 2/2 通过，覆盖 challenge 恢复、同世代物理换连及异库共观测拒绝。该结果只接受后端共观测原语的资格。真实 Service→Repository、完整错接拦截、真实 COMMIT 丢 ACK 和同数据目录的实际 postmaster restart 均待验。

## 固定顺序

1. 在可信 admin 端签发时冻结 `(scope_generation, system_identifier, postmaster_start_at, database_oid, database_name, session_login_oid/name, effective_app_oid/name, server_version_num)`。用真实 `pg_catalog.pg_postmaster_start_time()` 读 postmaster 绝对时间，要求非 NULL、有限、带时区，精确比较其 UTC 时刻。它是数据库实例世代，区别于每个 backend 的 `backend_start`。scope 与 system identifier 保留原可信签发和新观察检查。
2. Store 只在 admitted pilot owning Session 的同一个已经 checkout 的 `Connection` 内执行。由于 fixture begin listener 已切换 app group，验证器先用常量 `SET LOCAL ROLE NONE` 恢复实际会话 LOGIN。在该角色读取 `session_user`、`current_user` 及二者角色 OID，要求两者等于许可的私有 LOGIN，并读取同一进程的 PID、库 OID/name、`pg_postmaster_start_time()`、原 `application_name`。按自身 PID 查唯一 client backend 自身统计行，要求该行 `usesysid/usename`、`datid/datname` 相符，`backend_start` 为非 NULL 有限 aware timestamp。核对世代和 LOGIN 角色属性。ROLE NONE 阶段只访问 `pg_catalog` 自身统计、角色与数据库目录及身份函数，明确限于 `pg_stat_activity`、`pg_roles`、`pg_database`、PID、postmaster start 与已列身份读取。禁止解析 `dayu_platform` namespace 或任何该 schema 关系，包括对 `regclass`、`regnamespace` 的强制转换、`to_reg*` 或通过未限定名解析该 schema。此段无 tenant context、组织根锁或业务 SQL。
3. 仍在同一个 owning transaction 同一个 driver/backend，以常量 `SET LOCAL ROLE dayu_platform_app` 恢复原受限有效角色。核对 `session_user/login OID` 未变且 `current_user/effective app OID` 正确、PID 与库身份未变，postmaster start 仍等于签发时刻。业务 schema/relation OID 及目录核验只在恢复有效 app 并核对角色后执行。有效 app 角色下不再尝试回读受限的 `backend_start`，后续使用步骤 2 已核的值。只在角色验证完成后才写本次事务局部的原 40 字节 challenge，原 LOGIN 不执行 challenge 或业务 SQL。
4. 原可信 admin 用新 `READ COMMITTED READ ONLY` 观察事务、`pg_stat_clear_snapshot()` 与原收敛条件核对 exact nonce/PID/backend_start/login/dat。该事务同时读 `pg_control_system` 和 `pg_postmaster_start_time()`，核对两者与签发项，确认当前 scope 世代；还须比对 app 观察的 postmaster start。成功后，同一 app Connection 在有效 app 角色下精确恢复先前 application_name 并读回，检查同 PID、事务活跃、同 postmaster 世代且仍为批准 app，才设置 tenant 和取得组织根锁。没有任何 access grant、`pg_read_all_stats`、role membership、begin listener 或永久 GUC 变更。
5. 任意身份形状、角色、世代或时钟不符，以及取消、断开、观察超时或恢复失效，回滚/关闭该拥有的 Session，净化为原修订约定的错误，计数为零的范围是 tenant/root/lower/其他业务 SQL。已有显式控制流取消按原 owning cleanup 后传播，不写成成功。不得重试、降级或在 LOGIN 角色开展业务。物理 reconnect 允许同 postmaster 旧世代上的新 backend PID/start，须完整重新核验。即使系统标识、库/角色 OID 和 Engine 仍相同，postmaster restart 也使旧准入作废。

## 验收与精确写范围

后续原生复验必须在真 PG16.14 中先观测同一 app backend 的两种角色和 LOGIN 阶段非空 backend_start，证明挑战、恢复、组织锁与 lower 的顺序。原受限 app、管理员观察连接与第二 postmaster 各自独立。覆盖新 PID 的 ACK 丢失回读、LOGIN/APP 阶段错角色，以及同数据目录重启后 system identifier 不变、postmaster start 改变的旧世代拒绝。错接分成两个独立用例。实际 Store 用相同 Engine/factory checkout 到真正第二 postmaster，匹配可比的 app 形状后因不同 postmaster start 在 observer 前拒绝，验明实际物理连接及 tenant/root/lower 零调用。另由测试直接调用真实 nonce 观察原语，保持异库 app backend 及其 challenge 打开，用原可信 admin 独立新统计快照证明在预期集群无法匹配 foreign backend。观察原语测试仅证明 nonce 共观测，禁止伪造相等的 postmaster 世代、让 Store 绕过检查或要求自然碰撞。正向须证明一次真实 COMMIT 和同键旧结果。每个拒绝须证明到达指定判定、真实 rollback、原值/角色不泄漏及业务 SQL 零。

实施允许范围为 `dayu/investment/storage/_b1_reserve_pilot.py`、`dayu/investment/storage/postgres_jobs.py`、`tests/integration/investment/test_b0_b1_typed_reserve_pilot.py`，并按 `AGENTS.md` 的 tests 文档触发，在实际测试通过后同步 `tests/README.md` 的合成测试说明与精确运行入口。原存储文件 SHA-256 `95972f934d2686b4fade21ec408e4b424afb19ed0cbe95457174ebffe6da3104`，原 fixture `8268fc168917965ca87735390c7837f805075eeaf25f05f4751e3b92766d9980`，`AGENTS.md` `a23286913c328e1041659a8bc58c49345a23cec89ab78127123228a532f9296e`，原 `tests/README.md` `43f3723cfe02bb126d5f3032b1a68bad7e1733678ee464f6fe36c7fc6e9446ba`。普通启动和其他 B1 调用保持既有边界。先由独立复审重算并确认 H/M/L 0/0/0，物理复验结果另记。本文未改原计划、工作树源码或数据库。
