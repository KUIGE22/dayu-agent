# Host V3 运行时 NO_IO 预留

## 裁决与冻结输入

本轮裁决维持十表 V3 DDL 和即时、RESTRICT 外键。§6.6 的 `no run` 指 **Host 尚无可观察、可执行的逻辑运行**。预留写入一行物理 `runs.created/v0` 与同键 escrow。落盘父行满足外键，PREPARATION 与运行发布由唯一 V3 writer 区分。该决定修订 §6.4 的普通运行读取、清理和相应静态 operation manifest，尤其替换 `RUN_LIST_V1` 当前仅允许读 `runs` 的规定。保留原状态枚举、row_version 语义、FK、去重键、V3 版本与升级前驱。物理优先顺序为父行 → slot → receipt → singleton/epoch → COMMIT；递延 FK 只能推迟检查到 COMMIT，仍无法保存已提交的无父槽。拆独立预备表或改 FK 会涉及 schema golden、部署激活、workspace migration、旧链回读和 retained receipt 转接。

HEAD `ff6e11edcc1b24649bea23b49bfcd02da73ddbc8`，tree `cfb34d76c49ce5e15755ae6f745e873652ef3d42`，分支 `codex/primary-host-v3-runtime-slot-20261119`，初查干净。源码相对路径以 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119` 为根。设计源位于项目外层 `docs/quant-agent-shadow-trading-design.md`，重点为 §6.1、§6.3、§6.4 L1188–1254、L1338–1346、L1350–1473、L1482–1528 与 §§6.5–6.6。

| 冻结输入 | SHA-256 |
| --- | --- |
| 外层设计 §§6.1–6.6 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` |
| `AGENTS.md` | `a23286913c328e1041659a8bc58c49345a23cec89ab78127123228a532f9296e` |
| `dayu/host/host_store_schema.py` | `e1fa5a09a299cbebcb9af1fa0a9d971e9d5905dc192ef53653820738e9833f0d` |
| `dayu/contracts/run.py` | `4bbae22fda99bbabacdfc272a6179117abd6be9af1737a3a871b7e1651279aae` |
| `dayu/host/host_store.py` | `ec1a7e9739c59b2a62c5b74360f8a3ed26946f5391995313eee27bcc83533607` |
| `dayu/host/run_registry.py` | `1b6e7de83151ed77cf5988ef0d4904dc45cb324f6cce3f7115c26371643d9f9e` |
| `dayu/host/host.py` | `527f75ebb9bef85373cbe4465be01118aa2ea460a26b939d9770a2fb93ea32d0` |
| `dayu/host/executor.py` | `d8de5420693a3ab3697b3d0338cac516e35a8c16cfd2d0dd1f1d8fb51a171106` |
| `dayu/host/host_cleanup.py` | `862f0947e3c6a91468b24a91f3dcca64af5e93b9ca32393f367c0272083bbb15` |
| `dayu/contracts/agent_execution.py` | `6998e84de0673fb6020852df387536954254b608ef2ed0b279eded91a6b32d45` |
| `dayu/packaging/host_store_v3/runtime_broker.py` | `c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880` |
| `dayu/services/job_service.py` | `b5096943ade8216f82d111fb3e03bf474a04cbf13446626f4b4db1900a078a49` |
| `dayu/investment/storage/postgres_jobs.py` | `f3f951f1a8025ff34d01c50bcc9b9be607099c49e0a6712a0706dd8da9fa076c` |
| `tests/integration/investment/test_b0_staged_primary_hold_bind.py` | `436a9b7c07320c6cf6478368ef2291a3d800c1f331c814e4631d75777f41c216` |
| 同级 `host-v3-no-io-staging-qualification.vjNkXp/owner-sequence-qualification-plan-20261119.md` | `7bf6d955eea658f034c1930a66d5ef4a512dc8513be653b36b8008f521d52373` |
| 同级 `host-v3-no-io-staging-qualification.vjNkXp/qualification.json` | `7d5bc6bcf1ff9bc739b45707a097373aba5b3cd4d8f1f292a752f3b448ba843d` |

资格证据记录 SQLite 3.50.4、缺父 INSERT 原生 FK 约束拒绝、回滚零行及父+slot 同提交独立读回。WAL/FULL/FK 由资格探针执行并断言，冻结 JSON 未含这些 PRAGMA 字段。当前 `runtime_broker.py:43,72` 只有 P0 `NOT_ACTIVATED`，静态业务注册、中心 writer、普通 V3 客户端均未实现。`HostStore` 的 `get_connection` 及唯一现有 legacy 获取入口明确拒绝 V3；`SQLiteRunRegistry` 现行普通读取和清理是旧直连。上游已经有合成真实 PostgreSQL Q12→O18→B1→HOLD/BOUND→原 R3 `PostgresJobStore.issue_bound_agent_send_authority` 验收。`JobService` 目前具有原治理入口和 HostRunReader，无该公开中立 issuance 方法。采用冻结 R3 Store 及现有结构作为 PG 资格输入，计作 staged 上游，不能记作普通运行入口接通。

## 精确可见性与后续 Host 路径

V3 handler 在每次业务投影和写入 CAS 使用同一规则。物理 `runs.state='created' AND row_version=0` 且存在同键 escrow 是 PREPARATION。规则涵盖 NO_IO、SEND_INTENT 及发布前隔离或恢复留存；单看 escrow 当前状态会把异常的已占位父行泄漏成普通运行。无 escrow 的 `created/v0` 是普通运行。NO_IO 或 SEND_INTENT 加任意已发布 Run 后像属于完整性失败，仅可由专门恢复处理。普通方法不得改写 escrow 所属的父行；已发布的 escrow 运行可读但其写入走有相应治理证明的专门 handler。

| 消费点 | 修订后的 V3 行为与新增读取 |
| --- | --- |
| `RUN_READ_V1` 与 `RUN_LIST_V1` 三种分支 | 原排序、owner NULL 匹配和返回契约保留。读集合改为 `runs,run_outcome_escrows`，快照内除去 PREPARATION；原清单中用于 epoch/root 的 singleton 读取继续由共同 owner 完成。Host/JobService get_run 及 Admin/CLI/Worker/Scheduler 观察都得到逻辑 ABSENT。 |
| `RUN_CREATE_V1`、`ensure_reserved_run` 及转移/取消 | 普通创建同物理 run_id 报 IDENTITY_CONFLICT，禁止认领预留物理行；前置与写入 CAS 同事务复查 escrow。普通 start/queue/cancel/settle 都不能穿透；对原有无 escrow 运行保留原状态机。既有 session/receipt/singleton 表集合之外补 escrow；公开不透出隐藏完整行。 |
| 活跃扫描、进程 shutdown 兜底、孤儿清理 | 三种普通扫描都藏 PREPARATION。候选选择和写入 CAS 双重排除 escrow 所属运行及 OUTCOME_PENDING_COMMIT；后者尚需后继扩展 `RunState`。恢复租约即使超期也不赋予 generic orphan writer 权力。无 escrow 老化失活运行照常收敛；合法并发后像必须重查版本和保护条件。 |
| session clear、`Host.clear_session_history`、离线 admin purge | A2 仅允许 session 为 NULL，避免引入 session 执行资格。后续使用统一 `SessionMutationBarrierV1`。普通活动成员快照隐藏预留父行；BEGIN 同快照显式探测同一 session 的隐藏未完成 slot 并有界拒绝/待恢复，后继版本冻结闭合判别。若边界先于 reserve，后者在同一 writer+session 检查中拒绝。禁用切换期的独立 SQL purge，重写为相应 typed operation 后启用。 |
| `OUTCOME_ESCROW_READ_V1`、恢复候选及后继保留期 purge | 授权读可以看到隐藏/退役本地证据，要求完整 run/sink 绑定并校验父、slot 与原记录回执。只给恢复事实，没有发送资格。恢复候选保护原关联和租约；PG ISSUED/CONSUMED 优先。保留期仅在原 PG 精确证明、匹配 SINK_COMMITTED 哈希及 30 日后按 provider facts→escrow 的 FK 次序删除；如属仍隐藏的原物理父行，再同事务删 exact created/v0 父行，禁止变成普通 CREATED。已发布、无依赖的终态父行按原保留策略。 |

后继发布使用既有命名 `OUTCOME_ESCROW_TRANSITION_V1` 的目标分支，要求 NO_IO→SEND_INTENT 已真实持久、PG exact CONSUMED 已锁后提交并回读、内部同一可信运行 owner 和原 authority。一个 SQLite 事务作 SEND_INTENT→COLLECTING 与父 CREATED/v0→RUNNING/v1，写 broker 的 started_at 及 receipt；普通读取首次可见。普通 `RUN_CREATE_V1` 和历史读取无此能力。丢失 PG consume 后的任何 ACK 都不能依本地 absence 取得新 provider 权力。A2 留在 NO_IO，不实现该后继 transition、consume、provider enter、关闭、结算或 rollout。

真实入口后继接线为原中立上下文沿 `Host.run_agent_and_wait`、`HostExecutorProtocol`、`DefaultHostExecutor` collect/stream/preparation 和 agent builder 的现有调用链同对象传递。非空分支在任何旧 `_ensure_reserved_run_record`、Agent construction、permit/runner/provider 调用前，走 `HostStore.reserve_runtime_slot_v1` typed IPC 至同一个已验收 handler。普通 `context=None` 保留现有入口。中立上下文只投影其现有 `bound_parameters_v1()`，执行契约仍拥有 service/scene；禁止将 context 降级为 generic reserved_run_id 或序列化到 metadata/pending-turn。以后完整 V3 fork 从可信启动 composition 唯一选择，官方 legacy/包入口切换依次经过 F0_CORE、F0_DEPLOYMENT 和 accepted deployment/readback；普通应用不得对 V3 直接开连接或探测失败再落回 legacy。不能用临时 CLI、旁路 runner 或第二 broker 宣称这条链成立。

## 依赖顺序与第一个工作单元 A0

`A0 收据字节与物理 readback` → `A1 正式静态身份与唯一中心 owner，真实 ADMIN 激活` → `A2 同一 owner 的 NO_IO` → `B 真实 broker IPC 和 Host 普通消费路径` → `C SEND_INTENT/CONSUMED/发布与恢复`。A0 可立即进入独立 plan review。A1 开始才有 native SQLite writer authority，A2 开始才有 commit-unknown slot 和真实合成 PG 输入互证。按正式 rollout 要求，A2/B 的实现和 staging 证据不能授予 F0_DEPLOYMENT 或切换真实环境的权力。

### A0 可批准写集

仅创建 `dayu/packaging/host_store_v3/receipt_archive.py` 的 receipt schema/codec/逐行 readback 部分、`tests/application/test_host_store_v3_receipt_archive.py`、`tests/fixtures/host_store_v3/operation_receipt_schema_v1.json`、`tests/fixtures/host_store_v3/operation_receipt_schema_v1.cbor`。测试通过后更新 `tests/README.md` 的现行测试入口。设计 L1207、L1459、L4887–4890、L4988–4989 给出模块和 fixture 规范路径。A0 的单模块原生读回测试落在上述 application 路径；L4991 的未来 F0 包级 aggregate selector 随完整 archive/部署验收，不能当成本段已实现。`receipt_archive.py` 是冻结的单一 `HostStoreReceiptArchiveSerializerV1` 归属，仅实现其中本段需要的 row codec，后继扩展同一模块。设计的 downstream leaf 集合没有另一个 `receipt_schema.py`；开新模块并把它计入 manifest 会变更闭合叶集合。此段不创建 `receipt_fixture_registry.py`、`runtime_handler_registry.py`，不写 writer/broker/schema、套件覆盖封装或包入口。

HEAD 上静态叶1 `dayu/host/host_store_schema.py` 和叶6 `dayu/packaging/host_store_v3/runtime_broker.py` 存在，叶6仍是 P0。以下八个正式静态叶在 Git 和磁盘都缺失（按 L1195–1204 的 canonical 路径）：

| ordinal | 缺失文件 |
| --- | --- |
| 2 | `dayu/host/host_store_schema_fence.py` |
| 3 | `dayu/host/host_store_v3_operation_contracts.py` |
| 4 | `dayu/packaging/host_store_v3/static_activation_registry.py` |
| 5 | `dayu/packaging/host_store_v3/runtime_broker_handlers.py` |
| 7 | `dayu/cli/workspace_migrations/host_store_v3_cutover_client.py` |
| 8 | `dayu/packaging/host_store_v3/install_supervisor.py` |
| 9 | `dayu/packaging/host_store_v3/assets/macos/com.dayu.host-store-v3-runtime-broker.plist` |
| 10 | `dayu/packaging/host_store_v3/assets/linux/dayu-host-store-v3-runtime-broker.service` |

A0 开始时 `receipt_archive.py`、`receipt_fixture_registry.py`、`runtime_handler_registry.py`、上述两份收据 fixture 和两份 `archive_arrays_and_roots_v3` fixture 均缺失。已有 P0 和 F0 CORE cutover protocol 向量是另一契约，不可当收据向量。缺失若与后续提交不一致，以新冻结重核；不得因位图、临时文件、P0 路径存在或 archive 文件存在宣布可以构造正式 M。

### A0 实现合同

1. 唯一字段权威为设计 L1354–1458 的 103 行表，约束和合法分支以 `host_store_schema.py:379–560` 的原 DDL 为准。实现一份显式、完整、定序的物理列⇄整数键映射，解析对原 physical columns 和 exact SQLite 型别闭合，optional 一律带 canonical null。可用不可变按领域分组值分别保存 receipt identity/roots、transform、clear authority/stage/readback、repair、run cancel、boot/chain，避免无约束 bag。物理文本 SHA 恢复时验证小写64hex并无损↔bstr32，UUID/nonce 等按表用 bstr16 或32，无自动 coercion。Body 文本按原 tstr 的 UTF-8 字节和值忠实编码，除原字段合同明示外不另加 NFC 或 trim，也不自行修复。key101 真收据限定 1..253402300799999999，token retention 的独立上限 253404892799999999 依原 key24。严格拒绝重键、错序、尾随、缺/多键、非最短整数/长度、非 canonical TEXT、bool 充当整数、非法 UTF-8、越界 epoch/ordinal/field、文本/二进制互换、branch/nullability 冲突。hash 结构检查复用标准库。不把 P0 cutover JSON 或投资 C2 JSON 复用为 receipt CBOR。
2. `HostStoreOperationReceiptBodyV1` 是单一 0..102 integer-key map。派生物理三列不进入 Body。准确计算 `SHA256(ASCII DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1 || NUL || u64be(len(body)) || body)`；wrapper `{0: body_map,1: bstr32(receipt_sha256)}` 中 key0 是 map 值，完整长度 Body+37。物理 readback 输入定序完整投影，组合原 Body、复量 wrapper 并比 `canonical_receipt_byte_count` 与 `receipt_sha256`。key16 是由将来真正静态前像盲于下游地算出的 post-M，当前只解析/编码该值并支持只读地核对由内部验证者提供的 expected M；哈希边界不把 receipt hash 反馈给 key16。单条解析可检查 ordinal=post=pre+1、边界段 ordinal，链邻接和真实 activation 归后继。request/result 原字节与其已存 digest 必须逐字保留，不做内容重写；分 operation 独立校验其 digest 和 semantic-key 前像由同一后继注册 owner 负责。A0 不自造适用于全部 operation 的 digest 公式。
3. physical `canonical_archive_index_byte_count` 用 L1461–1465 唯一身份索引加适用的隔离类型成员判别和值。只实现生成单条 receipt 对应的成员字节并复量，不读写 archive 文件。key9 每条恰一个；key10 三个 discriminants CLEAR_STAGE、EXTERNAL_STATE、RUN_CANCEL 中至多一个；key11 只对 BEGIN、FAIL、REPAIR、COMPLETE 适用。continuation 的 exact BEGIN ordinal/hash 来自已类型验证的 BEGIN 回执，显式附带且比较全 session/incarnation/generation/request/token 身份，不从当前 row 或零值猜造；所需 BEGIN 缺失即 row-size/readback 证据不完整。对应 field-width diagnostic 与实际字节必须分别记载。A0 对可满足输入的单行/BEGIN 对完整验证三个物理派生值；链索引读取、归档封存、枚举和 capacity 仲裁属于 A1/后继。
4. 定义结构 bad row、错误 canonical bytes、hash/size 派生不符的 stable `HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID`，不透出请求字节/潜在私有 token。模块无 SQLite 连接工厂、SQL、锁、时钟、目录、activation writer 或 public IPC；测试 Native SQLite 只通过原 schema DDL 检查合成 row 的 CHECK 和 readback，不能以此宣称操作/epoch/activation 提交。签名保留静态强类型，中文 Args/Returns/Raises 和 AGENTS 的 Pyright/覆盖约束。
5. 独立黄金由冻结的 literal 列映射与第二个确定性编码器生成，不用 production serializer 自证。必须重现 L1459 原 Body/wrapper 565/602、580/617、598/635、622/659；第一个是字段下界诊断，后三为设计原一字节 request/result 向量，不当作正式业务完整 request。继续加实际形状的 MUTATION/APPLIED（NO_IO prospective Body 另列为未来诊断样本，不算已注册/可执行 operation）、ADMIN INITIALIZED、两个 TRANSFORM 分支、ROTATION 两分支、RUN_CANCEL 和 CLEAR BEGIN/FAIL/REPAIR/COMPLETE、聚合 external-state 的样本，覆盖每一 optional 字段非空与空路径、完整 subtype/index 和原型边界。独立计算原 RUN_CREATE identity member129B 与 ADMIN_INIT identity member146B，保留 233B 为 field-bound diagnostic。最小覆盖漂移为 key16 参与 Body 哈希且其取值不依赖该哈希、immutable request hash 与 raw payload projection、schema version/ordinal boundaries、正确/缺 BEGIN、token 过期上界、错 operation branch、弱 SQLite coercion 和索引派生字节错。固化 JSON 身份、二进制 companion 字节及 SHA，要求 golden 验证、原 fixture DDL CHECK、Ruff、Pyright、独立 code review 0/0/0。

### A1 前置与范围

用原冻结十叶和完整静态 operation projection 构造 `StaticDeploymentRegistryV1 → StaticActivationRegistryV1(bitmap) → M`。A0 所有 receipt 模块/fixture、运行时 join、derived counters、archive 摘要均是 downstream，不能参与 M。写前先冻结精确 F0 static paths/schemas/handler source 及交叉依赖，再按 A0 序列化器的同一 Body 实现唯一中心 owner、共享/独占 schema generation fence 和 `ReceiptFixtureRegistryV1(M)` 验证。最早可运行主机独立的 DAG/源码前像测试。已有 V3 epoch0 staging seed 可用于合成原 DDL，不能当可写已激活 writer。禁止临时 qualifier M、手工伪造 writer/receipt、少于10叶或伪 transform absent 绕过合法前置。

实际正向激活必须由同一个中心 writer 的 `ADMIN_INITIALIZE_OR_VERIFY_V3` 在真实受控 admin 阶段使用真实 installed-input 静态身份、exact one-shot capability 和 absent-mask。写时先算 post-M 再填 Body key16，插 canonical receipt 后同提交设置 singleton 定义元组；物理表存在的两个 transform admin 依原 L1338/L1346 规则提交，空候选仍保留对应真回执；最后验证 bitmap3。不得给普通 operation 设置 activation 或定义回执。A1 的职责止于让真实业务 handler 可以依赖经过验证的 owner admission；广泛 session recovery、provider lifecycle、UI 及公开 supervisor 启用独立评审。部署完整条件未满足时不切换 P0 console。

### A2 候选合同待独立冻结

A2 是未来同一 broker handler，测试环境可直接实例化已被正式 proof 准入的私有 owner，无第二 broker，生产入口接线归 B。A2 预期写文件集中已有中心 handler `dayu/packaging/host_store_v3/runtime_broker_handlers.py`、中立 `dayu/host/host_store_v3_operation_contracts.py`、确需复用 authority 编解码的 `dayu/contracts/agent_execution.py`、`tests/application/test_host_store_v3_runtime_slot_owner.py`、`tests/integration/investment/test_b0_host_v3_runtime_slot.py` 和职责对应 README，A1 完成后按实际分层再冻结。不许可提前改这些文件。本段全量候选给出 A0/A1 的下游检验对象。

1. **候选请求与 readback ABI。** 经审定的 neutral operation schema 名为 `HostStoreRuntimeSlotReserveRequestV1/HostStoreRuntimeSlotReserveResponseV1`，操作 `OUTCOME_RUNTIME_SLOT_RESERVE_V1` v1。申请 Body 冻结为 RFC8949 deterministic CBOR integer-key map `{0:1,1:authority_13_map,2:service_type,3:scene_name}`。A2 的物理 `session_id=NULL, metadata_json='{}'` 由 handler 常量给出；调用者携 session/nonempty metadata 时在 A2 的可信入口退出。service 为 1..64 UTF-8、scene 为 null 或 1..256 UTF-8，均 exact、严格 NFC、无 NUL/首尾空白。后继需按实际 metadata/session 需求版本化拓展，禁止接受 Extra。authority 复用 contracts 的 `_authority_cbor_v1` 0..12 与 `bound_parameters_v1` 顺序，五个 exact 非零 UUID→bstr16、规范 Host `run_[0-9a-f]{32}`、三 digest→bstr32、fence 1..2^63−1、UTC 微秒 0..253402300799999999、expiry>PG issuance、dispatch=0。闭合拒绝重复/错序/额外字段、非法 UTF-8、非最短整数或容器、bool、边界失配，以及 context 与实际 authority 的 correlation/run/sink 拼接。运行的 owner PID/start/boot 从可信已引入 peer/process observation 取得，时间来自 owner 真实 clock；这些从不来自 request，重放沿用原物理值。原 lease/token、SQL/path/callback/operation descriptor、provider/sink/lifecycle port、投资键均不入 IPC、回执或日志。
2. **候选稳定键和值。** `semantic_key_sha256 = SHA256(ASCII DAYU_HOST_RUNTIME_SLOT_KEY_V1 || NUL || u32be(len(run_utf8)) || run_utf8 || sink_bstr32)`；`request_sha256 = SHA256(ASCII DAYU_HOST_RUNTIME_SLOT_REQUEST_V1 || NUL || u64be(len(request_cbor)) || request_cbor)`。同 run 或同 sink 的独立物理唯一约束另列冲突。业务 result Body 拟固定 `{0:1,1:run_id,2:sink_bstr32,3:0,4:0,5:created_at_utc_us,6:'RUNTIME_SLOT_RESERVED_NO_IO'}`，键3为父版本、键4为 slot 版本。恢复返回同一 Body 和查证后的 receipt/epoch；`APPLIED` 为 durable result code，重放不另写 IDEMPOTENT 收据，不改 epoch/clock。读键使用相同 run/sink，读返回完整局部 slot 与验证过的原 receipt 身份，补足持久投影缺少的 PG issuance 时间使用原 canonical_request_bytes，不从 SQLite 其他时钟推导。预留新值竞合、既存同键无完整回执、孤立前驱、重复冲突或完整性错误分别返回闭合结果；同键13项中的任一合法值变化，包括 PG issuance 时间，都是不同字节和 `IDENTITY_CONFLICT`。历史结果与当前可变行按原 slot 规则分别验证；只读证据不生成新的权限。
3. **一次真实 transaction。** 在共享 schema-generation fence 下固定私有 SQLite 句柄，`BEGIN IMMEDIATE` 获取 writer，先校验 admitted 角色和闭合注册项，校验既存相斥 run/sink 与精确回执后才进入首次 mutation。若两边不存在，插入原物理 `runs.created/v0`，cancel lineage `NONE`，其他启动、终态、错误与取消字段 NULL；插入 `run_outcome_escrows` 同 `run_id`、12 authority 列、version0、NO_IO、envelope/manifest/sink/recovery 全 NULL。12列严格省略 `transaction_now_utc_us` 并把 reserved_host_run_id 映射到 `run_id`。检查 owner、FK、两行 exact 后像。按 §6.4 唯一键0..102 Body 序列化，key16 只取已计算 M，普通写保留定义回执/bitmap；将 `receipt_ordinal = post_writer_epoch = pre+1`、真实 boot/clock、前链与经复量的 canonical receipt/index 计数一并持久化。普通 reserve 的物理写集合严格为 `runs,run_outcome_escrows,host_store_operation_receipts,host_store_writer_state`；读取为同集合加 schema/fence 验证，sessionless 无 session 表。固定 apply-result/hash 复用 §6.4 中央 result 域，若符号或现有泛化公式语义还有缺口，独立 golden 审查后再编码。业务 roots 冻结为该 operation 精确匹配的两张表行的全列现有 V3 行标量规范前/后像，独立 fixture 明确 root 域、列序、类型和空集合值。禁止将派生计数、receipt hash 或 writer epoch 自己放入 Body 前像。COMMIT 后独立重新开只读健康连接，核对原 Body 按原字节回读；有未知态查证唯一键，不能直接重做。
4. **权限及接线边界。** A2 私有事务入口只接受已经验证的 registry entry 与持有同一 scope/generation 的内部 owner context，不收一条可选择权限、源路径或外部 Clock 的通用写 API。运行资格采用真实、当前合成 PG 原发行与原中立 context；只传其13标量，A2 在同根 SQLite 内不锁 PG、不自行消费 authority。后继真实 IPC 把允许的 `HOST_RUNTIME/OUTCOME_RUNTIME_SLOT_RESERVE` 与 outcome 证据只读的独立角色、用途、能力与 unit/build 列表一起冻结，所有 auth 先于 SQLite 打开。临时实验授权不会变成正式 peer 身份。owner 进程收到同一合成 PG 前驱时不能调用 sink 或 lifecycle；Guard 测试端口任一次调用即失败。

## 后继验收

- A2 合成真实 PG 重用 ff6e11e 原生已验收场景的 fresh R3 ISSUED 和对照只读。核对 PG HOLD/BOUND/ISSUED 完整链、neutral13 逐值、两业务行/一个 receipt/一个 epoch 同事务提交，原非目标关系和 PG 全快照不变。冷恢复只获取本地证据；provider、sink、worker 调用计数为0。
- 原生独立进程分别在父写后、slot 写后、receipt 插入后、singleton CAS 后至 COMMIT 前终止，核实四表原像。真实 COMMIT 成功后切断客户端确认，用新 owner 重新核验 schema/generation、boot、activation/receipt 链和同键 request，精确读回且零变化。同键异字节、同 run/sink 互斥、物理父行占位、坏读回均拒绝。双进程实际锁等待和落盘记录只有一个写入。记录 FILE/WAL/FK、PID/exit、提交点、四表摘要、外部调用计数和资源清理。
- B 必须复用 A2 handler 并经真实 Host 入口。覆盖 RUN_LIST_V1 三变体、JobService 观察、shutdown、孤儿选择和 CAS、普通创建/取消/开始冲突、startup+session 竞态、OUTCOME_PENDING_COMMIT、故障闭合与无 fallback。C 分别验证 SEND_INTENT/CONSUMED/publish、重启无 tokenless dispatch、expired ISSUED→原 O20 affirmative NO_SEND→O32、CONSUMED→MAX/READBACK_ONLY。正式 F0 安装/cutover 继续遵循原 gates。
- 独立 reviewer 按 SHA/干净树、证据范围和首个写集先验 A0；A1 的 closed source DAG、正式前像和真实 ADMIN 必须独立审查；A2 重新冻结 13/12、入口、实体读写集、candidate golden、准备可见性和精确 PG 前驱。不得把 A0 验收记录为普通 Host、激活或 NO_IO 已实现。
