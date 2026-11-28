# M3 可信真人会话 owner 计划

## 1. 状态与目标

- **状态**：`OWNER F1/F2 RERUN ACCEPTED / F3 DECOUPLED MIGRATION LOCAL PASS / FORMAL Q60 PROVIDER AND S5 OPEN`。
- **目标**：在不改变 shadow-only、无实盘、无券商写入的前提下，为已经封存的 Q60/Q68 人工决策建立可持久核验的真人会话权威。最终动作只能是
  `ACCEPT_SHADOW_RECOMMENDATION`、`REJECT` 或 `DEFER`，不得获得交易、资金、券商、模型执行或账本写入能力。
- **设计真源**：`human-session-provenance.md`。本文件是 M3 的实施控制文档，不替代该设计真源。
- **当前下一入口**：owner 已独立复跑 F1/F2。按后续裁定，M3 不再安装 Q60 前驱，在真实0008上以自身 schema/版本表安装0009；正式新装、重复安装、中段回滚及真实 CLI 调度已本地通过。证据与范围见 `docs/reviews/m3-f3-decoupled-install-20261125.md`。S4组合回归通过；S5诊断原生业务回归不能代替正式端到端，下一前置是正式 Q60 提供方。F4-b生产消费接线仍未完成。

## 2. 动机与直接证据

问题真实存在，且不是“已有 bearer 能否确认”的重复问题：

1. `human-session-provenance.md:17,37` 明确现有合成路径不构成生产真人会话来源，当前 checkout 没有可信签发者。
2. `human-session-provenance.sql:1-24` 的唯一真人入口恒定返回
   `HUMAN_SESSION_AUTHORITY_UNAVAILABLE`，并且应用、审计及系统执行角色均无执行权限。
3. `dayu/services/investment_brief_review.py:22-169` 只接受固定 HMAC-SHA256 合成 issuer；模块、类型、错误码和数据库入口均明确为 synthetic，不能改名复用为真人权威。
4. `dayu/investment/domain/identifiers.py:205-260` 的 `Principal` 是公开构造器，源码明确说明它不证明认证 provenance。
5. `dayu/investment/config.py:442-465` 只保留 `auth_key_env` 的环境变量名称；当前源码没有消费该值，也没有定义 issuer、audience、subject 映射、撤销、MFA/用户在场或 key rotation 语义。仅凭该字段不能推导真实身份合约。
6. `synthetic-brief-session.sql` 与 `synthetic-brief-decisions.sql` 已证明合成路径能把签发、应用 bearer、Q60、操作键、动作及 ACK 丢失恢复绑定，但它们的 role/table/function 名称和信任源均明确为 synthetic，禁止作为 production 兼容层。
7. 当前 Alembic 普通历史封闭到 `0008_candidate_intake`，`env.py::_run_historical` 与 `_f0_baseline.py`
   明确核对封闭的八文件版本集合；直接把 M3 文件塞进原 versions 会破坏合法安装。按已批准 OD-7，M3 使用新的
   Alembic revision 目录，通过现有 `assert_historical_migration_scripts(extension_path=...)` 正式扩展点
   核对原八文件后追加新 revision，并由 `dayu-cli init` 插件调度。新环境与原历史共用版本表，只增加新 head；
   不修改 F0、既有 revision 或固定 SQL。新迁移必须验证原 Q60/应用授权边界已安装，缺失时整体拒绝。

## 3. 架构裁决

### 3.1 分层

保持 `UI -> Service -> Host -> Agent`，本单元不让 Host 或 Agent 成为认证提供者：

```text
UI transport
  -> Service: exact Q60/Q68 + exact action + opaque assertion
  -> HumanSessionAuthorityProtocol: verify assertion/challenge, no database write
  -> HumanSubjectMappingRepositoryProtocol: map trusted authority+subject binding
  -> HumanDecisionRepositoryProtocol: atomically persist verified session + action + original app authorization
  -> existing shadow-only Q60 acknowledgement / decision evidence
```

- UI 不能提交 actor、tenant、issuer approval 或 assurance 结论；它只提交目标、动作和 opaque assertion。
- Service 拥有业务编排和 exact challenge 比对，不持 SQL、engine、role、DSN 或事务策略。
- verifier 只验证外部认证证据，不写数据库，不构造 `Principal` 作为认证证明。
- storage 拥有 subject mapping、事务、锁、提交未知恢复和只读历史核验。
- Host 只维持生命周期、取消和治理；本单元不把 Host session id 冒充真人身份。
- Agent、模型、研究 worker、SYSTEM executor 均不能调用真人决策写入口。

### 3.2 必须保持的安全不变量

1. `shadow-only` 是数据库可验证事实：目标 Q60 必须 `REVIEW_REQUIRED`，且 `executable=false`、`live_activation_allowed=false`、`writes_broker=false`。
2. 身份来自 verifier 输出和数据库中由独立 owner 预置的唯一映射，不能来自请求参数、`Principal(...)`、Host session id 或应用 bearer 自报。
3. action challenge 必须完整绑定 tenant、Q60/Q68 键、operation id、动作、随机 challenge id、签发/截止时间；任何字段漂移均拒绝且零业务写。
4. 首次持久动作在同一 PostgreSQL 事务内 fresh 验证：subject mapping、原应用 bearer/RBAC、会话未撤销/未过期、精确 Q60、操作键和动作。
5. 锁顺序固定为原 human-review action lock，再锁真人 session；撤销与动作串行。授权、映射或撤销在取锁后重新读取。
6. 已提交动作不可更新、删除、覆盖、改绑会话或补挂 provenance；相同 operation 的 byte-equivalent 重试只读回原结果，漂移重试冲突。
7. commit 结果未知时，以 exact operation id + challenge digest 在新连接恢复；绝不自动生成新 operation/session/challenge。
8. 历史只读可在后续撤销后核验原动作、当时策略版本、认证时间、验证时间、证据引用摘要和撤销时间；不保存原 token、assertion、MFA 响应或 secret。
9. verifier 不可用、配置缺失、撤销状态未知、映射多行/缺失或审查未通过时 fail closed；不得回退到 synthetic 或普通 bearer 路径。
10. 不修改现有 ACL；新对象默认 `REVOKE ALL FROM PUBLIC`，只在 owner 批准的独立新角色上授予最小新对象权限。

## 4. 明确非目标

- 不接真实资金、券商 API、订单路由或 live execution。
- 不允许人工动作直接生成、修改或提交交易提案；它只记录对既有 shadow 推荐的选择。
- 不把 synthetic HMAC、`DAYU_PLATFORM_AUTH_KEY`、Host session 或普通 API bearer 升格为真人证明。
- 不修改已哈希固定的 staged/preal SQL、manifest、F0 历史文件或 authority 摘要。
- 不为旧路径提供 re-export、透传 wrapper、兼容常量或 facade。
- 不在本 work unit 内选择真实 IdP、认证协议、MFA 等级、密钥轮换或映射 provisioning owner。

## 5. 已裁定的 owner 决策

OD-1 至 OD-8 的建议值全部采纳；每项采纳日期为 **2026-11-25**，依据均为 **owner 为唯一操作者且已授权**。
部署时的实际 issuer、audience、凭据和映射仍由 owner 提供；缺失时关闭，不填写伪造的生产值。

| ID | 状态 | 已采纳决定 | 采纳日期 | 依据 |
| --- | --- | --- | --- | --- |
| OD-1 | 已裁定 | 单一 IdP 的最小 OIDC/JWT+JWKS adapter，不建立通用框架 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-2 | 已裁定 | 固定 issuer/audience、单一算法白名单、有界 assertion；配置缺失即拒绝 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-3 | 已裁定 | 唯一 owner 预置并撤销唯一 subject 映射，保存审计摘要；接受无法双人审核的残余风险 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-4 | 已裁定 | 每个 exact Q60 动作使用一次新 challenge；断言有效期最多五分钟，不额外声称 MFA/用户在场 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-5 | 已裁定 | 撤销状态或 JWKS 不可得一律拒绝，不使用缓存兜底 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-6 | 已裁定 | 独立 verifier DSN：`DAYU_HUMAN_SESSION_VERIFIER_DSN`，与 app/bootstrap/recovery 不复用；credential lifecycle 由 deployment owner 管理 | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-7 | 已裁定 | 新增 Alembic revision，经 `dayu-cli init` 正式迁移链安装；不修改 F0、既有 revision 或固定 SQL | 2026-11-25 | owner 为唯一操作者且已授权 |
| OD-8 | 已裁定 | 只持久化 `(issuer, sub)` 的 SHA-256 定长绑定，不保存原始 subject | 2026-11-25 | owner 为唯一操作者且已授权 |

同日补充裁定：`DAYU_O20_PROFILE_SCHEMA=DISABLED|B1|PREAL`，默认 `DISABLED`；P-REAL 身份从
`DAYU_O20_PREAL_IDENTITY_FILE` 指向的已签发 JSON 读取 `database_name/system_identifier/database_oid`，
缺失或不合法即拒绝；Host relay 使用独立的 `DAYU_O20_HOST_RELAY_DSN`，credential lifecycle 归 deployment owner。
代码仅消费这些配置，不创建或猜测生产凭据，不复用 app/bootstrap/recovery/verifier 登录。

## 6. 实施切片

### M3-S1：provider-neutral typed boundary

**状态**：`COMPLETE / 无 schema 与 runtime 接线`。

**目标**：冻结不会替任何 provider 作决定的严格类型和协议，使后续实现无法把请求自报字段当认证事实。

**只允许新增文件**：

- `dayu/investment/domain/human_session.py`
- `dayu/services/human_session_authority.py`
- `tests/investment/test_human_session.py`
- `tests/services/test_human_session_authority.py`

**类型与行为**：

- `HumanDecisionAction`：仅三个 shadow 动作。
- `HumanDecisionTargetV1`：tenant UUID、完整 Q60/Q68 key、operation UUID；字段严格、非空、hash 小写 64 hex。
- `HumanDecisionChallengeV1`：target、action、challenge UUID、issued/expires UTC；`issued <= now < expires` 的时钟判断由 verifier 实现，纯类型只验证顺序和有限边界。
- `VerifiedHumanSessionV1`：authority UUID、policy version、32-byte opaque subject binding、session UUID、authenticated/verified/expires UTC、32-byte evidence reference、原 challenge；不包含 secret、token、raw subject、用户自报 actor 或 `Principal`。
- `HumanSessionAuthorityProtocol.verify(assertion: bytes, challenge: HumanDecisionChallengeV1) -> VerifiedHumanSessionV1`；实现必须逐字段回显同一 challenge，异常统一为无敏感信息的 `HumanSessionAuthorityError`。
- `UnavailableHumanSessionAuthority` 永远抛 `HUMAN_SESSION_AUTHORITY_UNAVAILABLE`，用于未装配时显式 fail closed，不作为兼容 facade。
- assertion 只在 verifier 调用栈中存在；类型和异常 repr 不得泄漏原字节。

**测试**：

- 三动作正例；未知动作、bool-as-int、零 UUID、错误 hash/binding 长度、naive datetime、时间逆序负例。最大认证年龄和有效期属于 OD-4，由真实 verifier policy 决定，S1 不擅定时长。
- protocol runtime shape；unavailable authority 零副作用且错误稳定；assertion 不出现在 dataclass repr/异常。
- `pyright` 零新增错误，单文件覆盖率至少 80%。

**完成信号**：新模块不被 production composition 导入；单元测试、pyright、diff-check 通过。

**完成证据（2026-11-25）**：

- 新增四个批准文件，未修改 production composition；静态 import guard 通过。
- 目标 pytest：`7 passed`。
- 四文件定向 pyright：`0 errors, 0 warnings, 0 informations`。
- 单文件覆盖率：`human_session.py 97%`、`human_session_authority.py 100%`。
- 四文件 `git diff --no-index --check` 均通过；`Any/object/type:ignore/pyright:ignore` 扫描零命中。
- 仓库级 pyright 另有 305 个既存/环境错误，均不位于 S1 四文件；本片未修改或掩盖这些错误。

### M3-S2：持久协议与 PostgreSQL schema

**状态**：`LOCAL VALIDATION COMPLETE / 2026-11-25`。

**目标**：建立独立、不可变的 subject mapping、session/action intent、action evidence、revocation 和 readback；保持原 Q60 应用授权与决策原子性。

**预期新增文件**：

- `dayu/investment/storage/human_session_protocols.py`
- `dayu/investment/storage/postgres_human_sessions.py`
- owner 批准路径下的新 Alembic revision（名称和 revision 由 OD-7 决定）
- `tests/integration/investment/test_b0_m3_trusted_human_session.py`
- `tests/integration/investment/m3_trusted_human_session_fixture.py`

**禁止提前做**：复用 synthetic tables/functions、在普通历史后擅加 revision、修改 F0 source digest、在应用 role 上新增表 DML、测试中直插 production mapping 冒充 provisioning。

**验证要求**：真实 PG16；新旧安装、重复安装、迁移失败全回滚；ACL/RLS/owner/role membership；跨 issuer/subject/tenant/actor/session/operation/Q60/action；撤销竞态；映射撤销；提交 ACK 丢失；不可变 UPDATE/DELETE/TRUNCATE；应用/SYSTEM/Agent 直写拒绝；原 synthetic 路径完全不变。

**实现与本地证据**：

- 正式 head 为 `0009_human_sessions`，通过原 F0 的 `extension_path` 核验原八文件加唯一扩展。
  新表由 bootstrap 持有，FORCE RLS 与 ALWAYS 触发器生效；原函数 owner 对新表仅 SELECT/INSERT，
  原表和原入口 ACL 不变。外键 RI 锁由新表真实 owner 执行，不向运行角色补 UPDATE。
- init 插件读取独立 verifier 配置；profile 默认禁用，B1 仅供隔离测试，P-REAL 必须读取已签发身份。
  O20 安装真源迁入产品 storage，17 份随包 SQL 与原固定资产逐字节相同；utils 只保留 Q32 候选操作。
- M3 与纯值/仓储/init 最终回归 `72 passed`（其中原生 M3 33 项）；含 owner/verifier/app 实际登录、
  同租户第二合法 actor、逐字段漂移四处零写、撤销先行锁等待、真实提交丢 ACK 只读恢复、目录漂移拒绝，
  以及新增角色/schema/version 的迁移后段失败全回滚。测试不直插 M3 mapping。
- 两 profile 既有矩阵与 M3/单元组合回归 `144 passed`；新增正式 P-REAL 首装与两次重入入口单独 `1 passed`。
  架构 `276 passed`；定向 pyright `0 errors`；`git diff --check` 通过。
  M3 各实现文件覆盖率 87%—100%，仓储 97%，O20 产品安装模块 88%；17/17 SQL 原字节核验通过。
- 隔离 VM 比宿主慢约 92ms 的失败由直接数据库时差证明；仅合成 fixture 从本容器 PG 取时，
  不放宽真实 verifier 的未来时刻拒绝、不添加运行时宽限。真实部署需维护 verifier/数据库时钟同步。
- 未连接非测试库，未配置真实凭据，未启用 S4 composition；尚不声称真实 IdP、UI 或部署签收通过。

### M3-S3：真实 provider adapter

**状态**：`LOCAL VALIDATION COMPLETE / PROVIDER DEPLOYMENT NOT OBSERVED / 2026-11-25`。

**目标**：实现 owner 选定 provider 的唯一 verifier；严格算法白名单、issuer/audience、时间、nonce/challenge、key rotation 和撤销。

**预期新增文件**：provider 名称确定后的单一 adapter 模块及其 fixtures/tests。不得先创建通用 JWT/OIDC framework。

**测试**：有效断言、错误算法/key/issuer/audience/subject、过期/未来/重放、challenge 漂移、key rotation、撤销、provider/JWKS 不可用、超限与 malformed；全部错误脱敏且零 storage 调用。

**实现与实际输出**：

- `dayu/services/oidc_human_session_authority.py` 是唯一具体 adapter；单一已配置 issuer/audience、同源固定 HTTPS
  JWKS/断言状态端点、固定 RS256、2048—8192-bit RSA 公钥；拒绝 token 自带端点、歧义 kid 和私钥字段。
  不做 provider 注册/发现、算法自动选择、缓存兜底、DB 调用或 UI 装配。
- JWT 最多 16KiB，端点 JSON 最多 64KiB；重复键、NaN/Infinity 常量、超限、压缩响应、重定向均拒绝。
  时间字段严格整数，认证年龄和断言寿命最多 300 秒；nonce 是完整挑战摘要，截止不晚于原断言、
  认证年龄和挑战三者的最早截止。每次验证重取 JWKS 和 active 状态，网络后重新检查时间。
- `(issuer,sub)` 以带域的二元 JSON 无歧义 SHA-256 绑定，大小写和 issuer 尾斜线不归一化；只返回摘要。
  同断言返回稳定 session 键，但新的验证时刻不冒充原验证事实；仓储精确重试始终使用原 DTO。
- 必须由 deployment owner 确认状态端点支持所用断言类型。普通 OAuth introspection 不保证支持 OIDC
  ID token；本实现不猜测该能力，缺失/未知状态一律拒绝。专用 HTTP client 的 TLS 与端点认证由可信装配负责。
- 最终 provider/authority 单元 `62 passed`，覆盖率 96%，定向 pyright `0 errors`；架构 `276 passed`。
  之前全纯单元组合 `466 passed`，随后新增四条 provider 负例并独立通过；`git diff --check` 通过。
- PyJWT 2.15.1 与 cryptography 50.0.2 已实装验证；四平台 CPython3.11 的增量解析均只含这两项与原有
  cffi/pycparser，公共/min constraints 已同步。正式 uv.lock 仅新增两包，原包记录不变；
  `uv lock --check --offline` 输出 `Resolved 222 packages`。固定 SQL 17/17 不变，包 lint 9/9。
- 未使用真实用户断言、真实 IdP 或生产凭据；不声称部署、真人在场、MFA 或 S4 已通过。

**协议依据**：[OIDC Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html)、
[PyJWT 官方 API](https://pyjwt.readthedocs.io/en/stable/api.html)、
[RFC 7662 token 类型范围](https://www.rfc-editor.org/rfc/rfc7662.html#section-2.1)。

### M3-S4：Service 编排与 production composition

**状态**：`SECURITY REOPENED / LOCAL RESULTS BELOW ARE HISTORICAL / 2026-11-25`。

**目标**：Service 将精确目标与动作交给 verifier，随后把 verified evidence 交给 storage；同一动作不允许 synthetic/普通 bearer fallback。

**预期新增文件**：

- `dayu/services/human_decision_service.py`
- `tests/services/test_human_decision_service.py`

**预计需要修改的已有文件（修改前必须再次通知用户）**：

- `dayu/investment/config.py`
- `dayu/investment/composition.py`
- `dayu/services/protocols.py`
- `dayu/services/startup_preparation.py`
- 对应现有 config/composition/startup tests
- `dayu/README.md`、`dayu/config/README.md`、`tests/README.md`（其中 `tests/README.md` 当前有他人未提交改动，必须等 ownership 清晰）

**验证**：配置缺失/空值/错误 provider fail-fast；未启动 Host/Fins/PG side effect；唯一 lifecycle owner；相同 app/issuer 数据库目标；close 恰好一次；Service 不持 engine/session；production 未批准时保持 unavailable。

**已实现边界与证据**：

- 新增 `human_decision_service.py`、公开纯值 `domain/human_decision.py`、私有资源 preparation 和 storage runtime admission。
  修改获批四个既有文件 `config.py/composition.py/services/protocols.py/services/startup_preparation.py`，无 SQL/ACL 修改。
  8 个完整真人配置项显式开启能力，缺省禁用；固定采用 owner 裁定的 verifier/profile/relay/identity 配置名。
- 默认 provider 仍四项；启用后同一 root 增加 `human_decisions`，不允许 custom provider 绕过。
  纯配置先行，保留 Redis/S3 只读准入顺序，真人 PG 只读准入早于 Fins filesystem recovery 和 Host 构造。
  app 引擎复用原 owner，verifier/HTTP client 独立且只有一个 ExitStack owner；关闭异常也继续清理所有资源。
- `challenge/verify/record/read` 分离。公开 Verified DTO 本身不是认证证明：数据库在任何原业务写入前逐字段核对独立 verifier
  持久事实，Service 不保留进程内授权缓存。已登记原事实可以在新进程继续 record；同断言返回原 verified_at，
  新 challenge 追加不可变替代关系，旧未决会话不能再提交，操作不会被过期未决会话永久锁死。
- 实际 NOINHERIT app 登录须在保留 session_user 准入后 SET LOCAL ROLE 到原 app group，才具有既有 API schema USAGE；
  未通过新增 GRANT 修补。角色/函数源体/ACL/RLS/ALWAYS 与同一物理数据库均只读校验，漂移拒绝。
- 实测出现验证时刻/后端时钟边界拒绝；新增 storage 时钟确认只读等待后端越过原 verified_at（最多 250ms 时差、500ms 等待），
  过大或不可确认即拒绝，不改字段、不加断言有效期、不移除原 SQL 的未来时间拒绝。
- 新增 Service/startup/runtime 纯单元；既有 startup 测试仅新增 optional-env 隔离 fixture，避免开发机配置意外连接 verifier。
  原 66 个 startup 用例保持通过；补测 default 四项/启用五项、close 一次、close 异常继续清理、S3→PG→Fins 顺序与零副作用拒绝。
- 真实 S5+相关单元覆盖组合 `232 passed`；八个受影响实现文件覆盖率均 ≥80%（总计90%，startup 精确471/588），
  对应 pyright `0 errors`；架构 `276 passed`，未改白名单。后续 optional-env fixture 的定向回归仍通过。

### M3-S5：端到端 shadow 人工闭环

**状态**：`SECURITY REOPENED / FIXTURE INVARIANTS DO NOT PROVE FORMAL FRESH INIT / 2026-11-25`。

**目标**：在隔离数据库从已封存 Q53/Q68/Q69/Q60 记录真人动作，跨进程只读核验，不触发交易或资金副作用。

**预期新增文件**：独立 integration fixture/test；不得改已哈希 SQL 或复用 synthetic 证明。

**验证**：三动作、同键重放、漂移动作拒绝、commit unknown 恢复、撤销前后、跨租户、旧普通确认冲突、Agent/SYSTEM 直写拒绝、broker/资金/订单表零变化、原 ledger writers 与收益风险成本证据字节不变。

**独立复跑入口与真实断言**：

```bash
source .venv/bin/activate
python -m pytest tests/integration/investment/test_b0_m3_human_decision_end_to_end.py -q -s
```

- 最近独立该文件输出 `21 passed`；完整相关回归 `232 passed`。同一真实封存 Q53→Q68→Q69→Q60 显式 join 验证；
  独占 PG16 + loopback HTTPS IdP，真实 TLS/RSA/JWKS/当前撤销查询，owner provision、独立 verifier 与 app，未造 synthetic 验证 DTO。
- 三动作及同键重放；8 种完整事实/目标漂移在 app 写前拒绝；真实签名的外租户 challenge 不能越过原 owner 映射；
  commit 真正落库后抛丢 ACK，回读为不同 Connection 和不同 backend PID、实际 READ ONLY，不新签发 session。
- 会话/映射分别覆盖撤销前拒绝和撤销后保留原历史；三动作、ACK 恢复和撤销历史都由独立 Python 进程在
  default_transaction_read_only=on 的连接核验全部回执字段。Agent/app、SYSTEM 使用真正独立 LOGIN，直接 INSERT 均拒绝。
- 不能只由“没有相关代码”推断：每个用例及整个 suite 前后完整比较全部原用户 schema 的 **144 张表逐行 record_send 字节**；
  仅允许原确认/人工动作两表和 M3 新表变化。声明的 shadow_cash_accounts/shadow_orders/shadow_order_events 均显式 to_regclass 存在并纳入保护。
- 给每张受保护原表安装测试专用 ALWAYS statement INSERT/UPDATE/DELETE/TRUNCATE 守卫，快照逐表核对实际覆盖与启用；
  违规尝试先 nextval 再拒绝，事务回滚也不能消除计数；整个 suite **forbidden_writes=0**。没有修改原 writer 或增加运行角色权限。
- **992 个原函数定义/owner/ACL 字节**前后完全相同；按真实列依赖分组的 **43 张收益/风险/成本证据表**逐表 SHA-256 前后相同，
  三个分组均有非空原数据；全部原 sequence 状态也比较（本夹具原序列数为0，不伪称存在序列写入证明）。
  cash 实际有3行，orders/order_events 为0行但 ALWAYS 守卫同样阻断首次插入并记非事务尝试，不拿空表行数代替验收。
- 最新完整证据 `workspace/tmp/m3-s5-invariants-edcbd8745f244a328b46e7f3e50a117b.json`，另有单文件复跑证据
  `workspace/tmp/m3-s5-invariants-855f0a75faef4ec7ab58605ddcd14dfa.json`：逐表/逐 writer 前后摘要、依赖组、完整保护范围和零写尝试，均无凭据。
  只有 S5 全部无失败才输出 INVARIANTS PASS；早期失败的局部快照已明确标为非验收。
- 固定 SQL 17/17 原字节核对通过，包 lint 9/9；F0/既有 revision 未改，未 stage/commit/push。
  这证明隔离 shadow 协议和不变量，不证明实际用户在场、生产 IdP 或生产数据库已部署。

## 7. 测试与验证命令

### 安全复核后状态（2026-11-25）

F1/F2 已本地修复并经定向静态复核，最终落盘六文件回归 `171 passed`，Python覆盖率97%，架构276项、pyright零错误。
F1 使用一小时 token/数小时前登录的真实 claim 形状；F2 覆盖二次验证、过期替代、两类乱序和真正新进程继续提交，
全量原表、writer与收益风险成本不变量仍显式核验。具体命令/原输出见
`docs/reviews/m3-security-f1-f3-fix-20261125.md`。

**F3 未解决，F4/F5 本轮未修，S4/S5 不能按前述历史数字收口。**
本机另用正式八份 revision 起独占新库，未 stamp/未装诊断父链，0008→M3 实际因缺 ACK owner角色而拒绝；
回滚后完整基线目录字节、0008 head保持不变，M3 schema不存在。现有诊断前驱不是可直接套入的正式迁移。

每个 slice 至少运行：

```bash
source .venv/bin/activate
python -m pytest <slice tests> -q
pyright <changed python files and tests>
git diff --check -- <slice files>
```

触及 schema 后追加真实 PostgreSQL 集成测试、迁移新装/重放/失败/ACL 套件；触及 composition 后追加 startup/config/composition 回归。不得连接非测试数据库，测试 DSN 必须由现有隔离 fixture 创建和销毁。

## 8. 文档与已有文件策略

- S1 只新增内部模块，不改变用户用法；不修改 README。
- S2 schema 若获批，依 AGENTS.md 通过现有 `dayu-cli init` workspace migration 链安装；不手写旁路安装器。
- S4 才同步 `dayu/README.md`、`dayu/config/README.md`、`tests/README.md`；修改前先报告文件名并确认没有同 worktree ownership 冲突。
- 本 work unit 不写根 `progress.md`：该文件当前尾部属于另一套 2026-08 扫描器流程，不是 shadow execution 控制真源。

## 9. Gate、停止条件与风险

- 用户禁止 stage/commit/push，故 Gateflow accepted commit、PR gate 全部禁用；每片以文件范围、命令和结果记录作为本地证据。
- 当前同 worktree 的 O20/F decoder、Host、provider lifecycle 与大量 integration test 改动均属他人；M3 不触碰、回退或格式化这些文件。
- 任一 slice 需要修改已有文件时，先在对话中列出精确路径，再动手。
- 发现真实 authority contract、migration authority、ACL owner 或 test database 边界不明时停止相应 slice，将问题追加到本文件待裁定清单；不得以 mock、synthetic 或宽权限代替。
- reviewer/子 Agent 未获明确授权，本轮不派发；实现后只能报告自检，不能冒称独立 review。

## 10. 每单元汇报格式

每个单元完成后，向用户以不超过 200 字报告：

1. 写入文件；
2. 验证命令与结果；
3. 未覆盖项及其 owner/后续 slice。
