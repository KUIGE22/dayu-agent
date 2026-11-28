# Host Store V3 A1 静态身份、中心写入和三段 ADMIN 资格计划

## 输入与当前状态

- 工程工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119`。A1 预检 HEAD `5c024e9f8977e0805e41a05369545cdce3a7496f`，tree `15a93f127f70692c2d53ace77a93e203ca08cf27`，Git 干净。A0 实现 `788fb22` 与独立证据已合入。开工前重验 allowlist 与所有物理输入。
- 设计 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。本计划使用其 L1188–1217、L1304、L1330–1346、L1459–1477、L1509–1534 及相关 HX。原目录和原用户权限模型成立。 [完整设计](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1188>)
- 已接受 A0 计划 SHA-256 `abe60f019c4c12e6d5cdc4cb1a334b6c1e282eb8bb22546dfb726d685f9f4cb4`。A0 JSON `f7be862287cb188f6e00fa765c94b27f60a39e4f456834b6ad5fbc2fbcbfc2e0`、CBOR `4ddfc554efea4f7501be4c4ac0dc7d54773c2c206032b015537b108decd041c6` 与 accepted tree 一致。52 个结构向量、51 行原生 DDL 读回资格不提供业务身份、授权或写入者。 [A0 项目计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-receipt-codec.md:71>)
- Darwin arm64 27.0.1 两进程 `flock` 读写互斥探针通过。该内核 `AF_UNIX/SOCK_SEQPACKET` 返回 `EPROTONOSUPPORT`，正向私有拓扑选隔离 Linux，当前 Darwin 负责拒绝矩阵。探针 SHA-256 `26a767bc3d64bec8d7eb25616d229092cd0ea6d7b3d11714e61c0c94a602cf47`。 [平台证据](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a1-platform-capabilities.json>)

交付边界是静态闭环和私有切换证据。通过条件为唯一中心 owner 使用真实静态输入与实际一次性授权，经原生 SQLite 产生并精确读回三个相邻 ADMIN 收据，最终 bitmap3。安装器及两个 service 描述符作为正式十叶交付，并在一次性安装根做只读字节验证。正式用户工作区、真实服务安装及启停、真实 provider、公开端点、普通 V3 客户端、A2 NO_IO 保持独立阶段。生产代码无资格测试模式和备用 owner。真实 `CUTOVER_EXECUTION` 依设计消费 P0、F0_CORE、F0_DEPLOYMENT、安装收据以及同一工作区的实际 quiescence/source readback。若一次性隔离环境也达不到这些条件，结果写为子组件和原生锁/协议资格，三段执行继续等待实际前驱。

## 依赖图与首个可交付改动

| 切片 | 实施入口与冻结输入 | 可独立核验 |
| --- | --- | --- |
| 1 静态路径与 preimage | 新建 `dayu/packaging/host_store_v3/static_activation_registry.py`，只实现闭合十叶的确定性编码/测量和纯 `StaticActivationRegistryV1` 四值 bitmap 编码。明确 sealed 安装清单的来源接口。 | 独立编码器核对十叶 framing、bitmap0/1/2/3、截断／错误域／顺序／路径／版本拒绝。当前两叶存在的树应明确报告八叶缺失，正式 M 构造失败。 |
| 2 宿主围栏与旧库前驱 | `dayu/host/host_store_schema_fence.py`，现有 canonical workspace/DB 解析，已接受的 catalog 和 legacy backup/upgrade。单独冻结锁文件父目录与跨代身份。 | Darwin 与 Linux 两进程测实锁互斥、临界区边界、拒绝漂移。用现有迁移 owner 代码路径原生验证合法初始 seed、备份、内容根、失败零变更。 |
| 3 全量 operation 目录 | `dayu/host/host_store_v3_operation_contracts.py` 单一闭合 descriptor source，`runtime_broker_handlers.py` 提供全部受信 handler 符号及精确代码哈希。分组并行准备完整条目，统一冻结投影和接口。 | 独立源扫描比对完整 44 行、canonical schemas、真实符号、静态读写集合、fence 与触发授权。重复、缺项、extra、空假 handler、预留授权及旧库 wrapper 均拒绝。 |
| 4 收据下游 | 从 accepted A0 补真实 archive 无文件 serializer、两份 `archive_arrays_and_roots_v3` fixture、完整 size projection，接独立 `receipt_fixture_registry.py` 与 join-only `runtime_handler_registry.py`。 | 原四域+段根、canonical 排序/重复拒绝、数组长度临界点和容量 `-1/0/+1` 独立金样。任一下游叶变化不改 M，单独阻止 downstream admission。 |
| 5 三段 ADMIN 逻辑和私有传输 | 静态 handler owner、FD-only `host_store_v3_cutover_client.py`、实际已接受 F0 source/maintenance authority、真实安装清单读取。所有写入集中同一 broker 私有 owner。 | 用真实 socket bootstrap、连接状态 capability、原生 DB 和独立进程读回，三段都用同一 owner。没有真前驱时执行路径 fail closed。 |
| 6 十叶发行合成 | 两个 canonical unit/asset、真实 `install_supervisor.py` 和静态 `runtime_broker.py` 边界。构建、安装到一次性目录并重新读取 exact file bytes。 | 完整十叶、两个干净构建稳定、每叶单变更矩阵、拒绝一处本机安装字节篡改。P0 console 维持原行为，实际静态切换按 F0_CORE 和部署独立 gate 处理。 |

首份实施定为下节的围栏与 preimage 两条并行 lane。切片 4 的确定性解析、切片 3 的分组资料和切片 6 的静态发行资料可继续准备，各自封盘再授权。三段原生验收等待所有依赖闭合。每项按开始时 Git 和外部输入 SHA 另做写集、plan review 与 code review。

## 首份独立实施与复核

先做本计划所定义的两条窄入口。两个提交可并行开发，在各自 reviewed source 和测试合格后合入。所有 A1 实现均以新的独立 plan review 0/0/0 和 Controller exact allowlist 作为开工条件。若本次只接受两条首份切片，后续合约与三段 ADMIN 实现维持待审。

| Lane | 建议最小写集 | 可交付行为 |
| --- | --- | --- |
| A1.1 Leaf framing | `dayu/packaging/host_store_v3/static_activation_registry.py`、`tests/application/test_host_store_v3_static_activation_registry.py`、`tests/README.md` 对应条目 | canonical ordinal/kind/path/version 满集封闭、单文件 bytes 独立 framing、十叶有序 registry serialization、三 digest+bitmap 的纯 M 前像、严格读安装 root 失败诊断。 |
| A1.2 Fence | `dayu/host/host_store_schema_fence.py`、`tests/application/test_host_store_v3_schema_fence.py`、`dayu/host/README.md`、`tests/README.md` 对应条目 | canonical owner-bound parent 内的真实 inode 生命周期，受控共享/独占 Linux/Darwin lock、timeout、recheck 和 release。没有数据库连接、业务代读写和 capability mint。 |

A1.1 只输出 immutable measured manifest words 与 encoded bytes。建议私有接口把 path 规格 Enum/冻结 tuple 与实测叶分开，实测记录仅有冻结 leaf spec、两个 bytes32 digest，不能把外部 arbitrary leaf/spec 传进 production measurement。单叶 encoder 可以全类型独立测试，完整 registry encoder 只接恰十个按固定顺序生成的内部测量结果。纯 M encoder 从严格 bytes32/bitmap value 计算唯一 preimage，在测试比对离线 literal vectors，不为调用者发运行凭证。installed reader 逐个打开 canonical 文件并校验，缺少一项就 stable failure，不返回 partial registry，公开测试报告可在已知 scope 独立列出缺失路径。复用确定性 CBOR 基本语义，避免导入 A0/downstream 代码，避免通用任意值 encoder 和重复逻辑。测试固定各域、bitmaps、源码动态生成大小宽度、多字节值、wrong set/order/path/version、文件符号/改名和大小漂移，并证实当前仅两叶的树无可用 deployment id。

A1.2 的仓库候选入口是 `HostStoreSchemaGenerationFence` 的受控 acquire 与持有期间的 `recheck`，入参为已绑定 canonical DB parent proof、SHARED/EXCLUSIVE 和 trusted deadline，private held object 绑定 PID、parent/lock file dev/ino 和 mode，自动释放。首份子计划必须把确切 parent 来源、文件 create/mode 和安全 inode 校验写成独立可检查合约。无可复用 proof 时先把机制限定在 Host 持有 parent FD 加 exact identity 的接口，不从 caller 可选路径或 stale proof 发行 fence。获取调用只做 flock 独占，不持有第二个仓库 DB owner。两条 lane 都不改变 legacy/P0 release 入口或目录、十叶里的现存文件、仓库 schema、operational registry、普通运行路径，也不声明部分身份是 M 的运行真值。

## 静态 preimage 与真实安装读取

以设计 L1195–1204 版序硬编码唯一顺序，`ordinal` 从 1 到 10，`artifact_version=1`。

| 序号与 kind | canonical path |
| --- | --- |
| 1 STATIC_SCHEMA | `dayu/host/host_store_schema.py` |
| 2 STATIC_SCHEMA_FENCE | `dayu/host/host_store_schema_fence.py` |
| 3 STATIC_OPERATION_CONTRACTS | `dayu/host/host_store_v3_operation_contracts.py` |
| 4 STATIC_ACTIVATION_REGISTRY | `dayu/packaging/host_store_v3/static_activation_registry.py` |
| 5 STATIC_HANDLER_BODIES | `dayu/packaging/host_store_v3/runtime_broker_handlers.py` |
| 6 CUTOVER_RUNTIME_BROKER | `dayu/packaging/host_store_v3/runtime_broker.py` |
| 7 CUTOVER_ADMIN_CLIENT | `dayu/cli/workspace_migrations/host_store_v3_cutover_client.py` |
| 8 USER_SERVICE_INSTALLER | `dayu/packaging/host_store_v3/install_supervisor.py` |
| 9 MACOS_RUNTIME_UNIT | `dayu/packaging/host_store_v3/assets/macos/com.dayu.host-store-v3-runtime-broker.plist` |
| 10 LINUX_RUNTIME_UNIT | `dayu/packaging/host_store_v3/assets/linux/dayu-host-store-v3-runtime-broker.service` |

源树的 1 与 P0 版 6 存在，其余八项未提交。读取固定可信安装根下的完整文件字节，包含既有末尾 LF。使用 canonical 相对 path，禁止 alias、symlink、目录逃逸及读取期间 inode、大小或其他可测 generation 漂移。打开前后同一文件身份比较只用于读完整性。身份 preimage 中不编码 uid、mtime、绝对路径、构建时间、文件系统 metadata 或 cache。安装侧只比较明确获准的十叶清单，允许发行物还有无关代码。与下游清单精确 path/逻辑 leaf 去重。源码扫描或测试输入不能授予可运行 capability。

```text
P = ASCII(DAYU_HOST_STORE_STATIC_DEPLOYMENT_LEAF_PREIMAGE_V1) || 00
    || u32be(ordinal) || u32be(len(kind_utf8)) || kind_utf8
    || u32be(len(path_utf8)) || path_utf8 || u32be(artifact_version)
    || u64be(len(file_bytes)) || file_bytes
leaf = {0: ordinal, 1: kind, 2: path, 3: version, 4: SHA256(P),
        5: SHA256(ASCII(DAYU_HOST_STORE_STATIC_DEPLOYMENT_LEAF_V1) || 00
                    || u64be(len(P)) || P)}
D = detCBOR({0: 1, 1: 10, 2: [leaf1,…,leaf10]})
deployment_id = SHA256(ASCII(DAYU_HOST_STORE_STATIC_DEPLOYMENT_REGISTRY_V1)
                       || 00 || u64be(len(D)) || D)
S = detCBOR({0: 1, 1: schema_id, 2: handler_id, 3: deployment_id, 4: post_bitmap})
M = SHA256(ASCII(DAYU_HOST_STORE_STATIC_ACTIVATION_REGISTRY_V1)
           || 00 || u64be(len(S)) || S)
```

字段 digest 为 bstr32，最短确定 CBOR，bitmap 只容已经定义的0/1/2/3。纯 hash 与 read-installed-bytes 两个单元分离。安装根与已接受 expected bytes 源由私有真实启动路径持有。叶4 可以测自身最终文件字节，自身源代码不嵌入最终 expected hash。expected deployment/installed hash 由外部被接受发行物固定。错误固定 `HOST_STORE_STATIC_DEPLOYMENT_REGISTRY_INVALID`，跨层逆依赖固定 `HOST_STORE_STATIC_ACTIVATION_REGISTRY_CYCLE_INVALID`。独立测试物理变更十叶中每一文件一次，验证 deployment_id 和所有 M 变化，重名/路径漂移拒绝，再逐一更改合法下游输入验证 M 字节不变。后两个静态子摘要支持预计算 golden 并校验实际定义，不允许写路径接受无证明的 bstr32。

## 44 条静态 operation 与待定合约

唯一顺序在设计 L1211。应保持 15 read、24 mutation、3 admin、2 internal 的分区及分区内顺序，`RUN_CANCEL_REQUEST_V1[TERMINAL_OBSERVED]` 等读回分支保留同一 operation id。两个 INTERNAL rotation 只在 broker 内可达。静态投影每行仅 `(operation_id,version,request_schema,response_schema,handler_symbol,handler_body_sha256,read_table_set,write_table_set,fence_mode)`，表集由实际绑定语句反证，写集合包含统一 receipt/writer state 写入，应用最小读写集。每行另有冻结的每操作授权、最大持久请求/结果、语义键、replay_scope、条件读回和错误集。设计 L1211 明确授权先于 SQLite open。 [操作注册权威](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1211>)

登记资料按现有 owner 所属路径准备；现有 SQL 或模型仅作为业务事实，经投影和连贯性复核后由中心 handler 持有。

| 分组 | 源证据 | 前置资格 |
| --- | --- | --- |
| 核心 schema/writer 与 runs | `host_store_schema.py`、`run_registry.py` | exact catalog、writer readback、原 run 状态和 cancel 原请求 lineage，终止读回不得写 receipt |
| sessions 与 history clear | `session_registry.py`、设计 L1213–1328、原 clear DDL 与 A0 branch 结构向量 | 当前 typed V3 durable clear / bootstrap / lease capability / paired external routines 尚缺；不能替代成旧删除逻辑 |
| 并发、pending、outbox | `concurrency.py`、现有 pending/outbox modules、host schema | 以现有写操作/PK/字段为基础重述固定 V3 投影，明确 CAS 和 session barrier 与全类锁 |
| outcome 与 no-I/O | 设计 L1186/1498–1504，`run_outcome_escrows` / `run_provider_receipts` 及 neutral `agent_execution` DTO | A2 持有真实成功和 ACK 资格；A1 目录须已有完整静态合约及真实可审查 handler，只有入口未启用。没有真实 handler 时暂不能接受 M |
| ADMIN / INTERNAL | 设计 L1338–1346、L1467–1477 | 精确定义 3 个 ADMIN 与 2 个 INTERNAL 请求/结果、前像、表集、受信分支；完整 PREPARE 序列化是正常容量边界依赖 |

源码及当前接受材料中没有 44 条全量 descriptor/schema 和五条管理员/内部 handler 源，无可直接引用的完整 schema/handler 子摘要前像。下列项目须独立封盘后再进入对应实现。此文件不宣布新协议字节已获批准。

1. 两种静态子摘要的确定性 map/array framing、domain、集合排序以及 schema golden 来源。现有 `_V3_CATALOG_SHA256` 是实际 catalog 校验，不能成为新摘要的全部。每条 handler body 还必须冻结提取范围或其他真实代码身份方案。若 handler 调用间接可变的实现，必须定义并审查覆盖方式，不能隐藏新写入逻辑于十叶之外。
2. 每操作 request/response schema 名、版本、字段番号、大小、完整读写集合和 replay 口径。闭合 registry 必须是真实列表，部分 projection 产出的 M、stub digest、空表集和测试替代 handler 不进入 owner admission。
3. 三段 ADMIN 的请求/结果 canonical body、capability/nonce/previous-stage/result/hash domains，`H('HOST_STORE_ADMIN_ONE_SHOT_V2',…)` 的逐字 framing。冻结 `transform_id/version`、pre/post ordered row root 和 `last_transaction_sha256` 的正式前像。原 A0 允许 request/result opaque，原 DDL 不约束上述摘要来源。
4. 私有 channel 消息顺序及长度、auth challenge、唯一连接对象、peer unit build 和 installed anchor。原 P0 12 字节 wire 只有不同协议 authority。复用其安全编码或 FD 原语前核对用途与字节，不因包名相似共享消息。
5. 静态表项允许的 semantic 封闭和 runtime 独立验收。将 read-only/no-row/不适用分支分别建模。由最终已接受 source freeze 绑定实际文件，修订任何其中的静态文件都将重算 M，不能依靠“同语义”保持旧 hash。

## 围栏、前驱与唯一写入落点

- `HostStoreSchemaGenerationFence` 的固定 basename 为 `.host_store_schema_generation.lock`。建议将其置于 `build_host_store_default_path(workspace).parent` 的同一受信 canonical 目录，冻结前核对维护 scope 的父目录/权限规则。循相对父 FD no-follow 打开和重校验，校验 regular、owner/mode、nlink、inode 及持锁期间的 pathname/device 同一性。获取使用真实 OS `LOCK_SH` 或 `LOCK_EX` 和有界 monotonic deadline。每段只能使用有效 held token，持有至 schema/事务/目录 fsync 完成，Fork/PID、inode replacement、释放或超时须关闭。普通 handler 用共享围栏，ADMIN/备份/迁移/恢复用独占。`.dayu_init.lock` 仍由 ADMIN 以固定顺序持有，先该锁再 schema fence、再数据库，避免与 init 等待反转。路径值、锁次序及 nested ownership 验收先与既有 outer owner 对齐。 [目录函数](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/workspace_paths.py:51>)
- `HostStoreCutoverControlV2`、真实 F0 admission、scope/fd 证据先于 `CUTOVER_TRUSTED_INTERNAL` 数据库 open。外层协议现成的 lock 保护 outer control，不能单凭它赋予 DB schema fence。现有 stock `HostStore` 和传统连接 / write transaction 在 V3 边界仍封闭。schema 层保留唯一 golden 和 `verify_host_store_v3_catalog`、`verify_host_store_v3_seed`、`initialize_host_store_v3_staging`，legacy 路径使用 `prepare_legacy_host_store_v3_upgrade` 的 A/B/C、preimage、严格 row 原字节复制，外层 owner 持有并提交事务。fresh 正式路径按 tempfile + V3 seed 校验 + fsync/no-replace publish/parent fsync；legacy 正常路径需采用合法五表/有限 normalizer。未经真实迁移 readback 的磁盘 epoch0 不具备 ADMIN 权力。 [seed](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:801>) [legacy owner](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_rebuild.py:184>)
- 两个 transform 都通过 `pending_conversation_turns.resume_source_json` 和 `pending_turn_id` 原物理列。原重命名递归处理 dict/list，碰撞已有新键时保留新值、移除旧键。剥离递归删除 `max_output_tokens` 键，不对字面字符串做替换。可复用这些业务规则。新中心 handler 在同一拥有的事务内按 binary PK 冻结候选集，严格 parse 候选、验证有界 canonical 输出和结构差异，仅更新该列，以 PK+原字节 CAS，逐行检查一致性及前/后根。对 malformed、duplicates、类型或输出越界的具体处理由待定 canonical transform 合约冻结，已确认 malformed rollback，原 legacy 路径跳过异常 JSON 的行为不适用。存在源表零候选须 `TRANSFORM_NOOP` 并提交。 [重命名规则](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/cli/workspace_migrations/host_store_rename_concurrency_lane.py:98>) [剥离规则](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/cli/workspace_migrations/host_store_strip_max_output_tokens.py:96>)
- 目标 mode WAL/FULL/FK、唯一 `BEGIN IMMEDIATE`、SQLite owner 强绑定原文件与经过核验的 schema generation。中心 owner 内取真实时钟及原生 boot 事实，单次运算冻结 UTC-us/monotonic-us 和 boot。原进程判活的宽松 boot/PID fallback 不扩进 receipt 正式授权。精确 UTC/boot 转换须绑定 Controller 冻结的受信来源，禁止用户数据/时钟注入生产路径。相同 boot 按 monotonic，跨 boot 按 UTC 和持久 writer 相邻 epoch/hash。锁内 `PRAGMA data_version` 只能用于同一连接短期观测。
- 读精确 singleton 和已有唯一语义键，先验证历史，再做新提交。有记录时比较原 canonical request/result/immutable proof 与正确代际，不执行 handler。新提交先评估投影和容量，构造 post bitmap、M 与 `ReceiptFixtureRegistryV1(M)`，计算 Body 字节、hash/派生计数和原表行。将真实业务 UPDATE（若有）、receipt INSERT 及比较 pre epoch/head/bitmap/defining tuple 的 singleton CAS 在同一次 commit。链头、active bytes/index/ordinal 与 receipt 同步。业务、precommit 或确定 COMMIT 失败回滚完整。COMMIT 结果不确定走同物理库重新 attested 连接，在未推进下一阶段前从持久事实验证一次；按 registry 唯一 operation/version/semantic-key/request-hash 精确查找。正常重开要能走 live 或真实 sealed archive 验证，A1 最早的三个 receipt 资格可使用全新开放首段。 [writer DDL](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:611>)

## 下游收据和归档

`ReceiptFixtureRegistryV1(M)` 字节依次为 deterministic map keys0–8：version1、M、Body schema、A0 JSON、A0 CBOR、archive serializer schema、archive JSON、archive CBOR、per-operation size table。key1–8 为 bstr32。摘要为 `SHA256(ASCII(DAYU_HOST_STORE_RECEIPT_FIXTURE_REGISTRY_V1) || 00 || u64be(len(map)) || map)`。生产 serializer 重测 actual/max 以及每条适用 index，A0 一字节 request/result 和 lower-bound sentinel 只作结构资格。四数组的独立编码器对原完整 definite array bytes、四个各自域、计数/长度 u64be 及自排除 segment root 做金样。覆盖 count0/1/2/3/23/24/255/256/65535/65536、exact key sort、重复及末尾字节、1 GiB/65,536 容量边界。使用真实 PREPARE candidate 和实际序列化判定余量。实际 ADMIN 候选字节在首次业务变更前冻结并通过检查。归档 sealed 读取必须由相同可信序列化器和 checkpoint 链查证；A1 的第一个 OPEN 段测试可断言归档为空，不能作为已有归档 workspace 的放宽。 [归档字节真源](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1467>)

## 最短正向顺序

1. 为一次性 Linux 用户和工作区准备 exact approved build，建立十叶校验与发行只读证据。重用已接受 launcher/service 观察和已关闭对 A/B/C 的前驱。维护标记、身份 FD、backup/restore 及 source generation 的证明由同一真实父进程取得。仅在当前 exact F0 功能与隔离安装证明都有效时进入 native gate。使用真实的 owner UID、boot/clock、socket options、peer/process、nonce 和单次 capability，合成的是业务行及工作区初始内容。
2. 父进程两端 readback Linux `AF_UNIX/SOCK_SEQPACKET|SOCK_CLOEXEC`，仅 spawn 同一 build 的一个 child，`close_fds=true` 与仅含 child FD 的 `pass_fds`。child 先确认唯一 fd>=3，核对 family/type/inherited CLOEXEC clear，再设置与读回 CLOEXEC，随后才发送 canonical request。子进程不持有任何数据库/parent FD，不发 SQL 或处理 service manager 状态。父进程在同一 private connection 对每一步分别铸造对应 one-shot。此 connection 与普通 Host 入口隔离。 [私有拓扑](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1334>)
3. 从原五表且两种 transform 源表真实存在的合法 legacy 路径进入，freeze 实际 absent mask 为0。初始化三元 prior proof 是 stage hash zero、ordinal0、receipt zero，prior bitmap0。真实初始化生成 `INITIALIZED` 序号1，persist actual business roots、M(0)，并在同一 COMMIT 更新定义元组。原 V3 物理表始终包含该 pending 表，默认三次提交用真实 present-table 路径。设计允许 absent source 的 zero-transaction 分支须通过冻结的真实 source absence authority；当前没有已批准的欠表 legacy variant，拒绝删表或设假 bit。若无可达前驱，只验真实 drift 拒绝，absence positive 按原设计继续跟踪。
4. 先精确确认段1 canonical result、定义元组、snapshot 和 bitmap，再授权 ordinal2 `ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1/HOST_STORE_REWRITE_CONCURRENCY/ADMIN_TRANSFORM`。一次真 commit 令 bitmap0→1；ordinal3 仅可在验证段2后铸造。`ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1/HOST_STORE_STRIP_MAX_OUTPUT_TOKENS/ADMIN_TRANSFORM` 真 commit 令 bitmap1→3。第1步 purpose/capability 是 `HOST_STORE_INITIALIZE/ADMIN_INITIALIZE`。同一 ADMIN critical section 消费 capability 与提交状态；在 COMMIT_UNKNOWN 时保留 readback 义务，既不能给新 capability，也不能盲目执行。历史 `ALREADY_APPLIED_READBACK` 与合规 `ABSENT_NO_TRANSACTION` 仍推进 stage-result chain，保持持久 receipt tuple 与 epoch 原值。所有权威和窗口按 L1338 的完整 V2 元组核对，expires≤issued+300000000 微秒，过期、错误 peer/build/unit/nonce/request、错 order 与 bitmap/前 receipt、旧 connection 或 public 调用一律拒绝下一次变更。 [授权顺序](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1338>)
5. 用新可信连接核对原 SQLite 目录、三个 ordinal、3 条收据逐字 request、result、wrapper、hash、索引和各业务 root。期望 epoch/segment ordinal为1/2/3，`prior_receipt_sha256` 为 zero、r1、r2，key16 为 M(0)、M(1)、M(3)，最终 bitmap3，定义 tuple为(segment1,ordinal3,r3)，active_count3，counter 为逐条实测和，head=r3。独立重算 native before/after roots 与文件读回。child 送一次 `CUTOVER_ADMIN_COMPLETE_V1`，退出0，父等待其 PID/start 并关闭私有 FD。此次资格先证明 endpoint 保持缺失和原 ordinary admission 拒绝；生产角色转接按 F0_DEPLOYMENT/CUTOVER_EXECUTION 正式 gate 使用同一父进程。
6. 正向场景一用 present table、三次提交并两次 `TRANSFORM_APPLIED`。从当前 `test_accepts_prepared_snapshot_and_historical_empty_snapshot` 的真实 `PreparedAgentTurnSnapshot` 序列化样本及合法父/终态行开始，在合成输入引入确切旧键后先让 `preflight_legacy_host_store` 原生核对，再进入正式入口。preflight 原生反序列化读取已知 projection，额外旧键能否通过具体合法分支交由一次性 test 验证。第二场景缩为 present empty/no-match，两次真实 `TRANSFORM_NOOP` 仍提交，从新连接看到三收据及一致内容根。测试数据生成不能调用生产 ADMIN 逻辑补造某一步的预期结果。 [现有合法快照样本](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/application/test_host_store_legacy_preflight.py:131>)

## 原生验收与封盘

- Static/DAG：十个实文件及真实 schemas/handlers，两个 clean build 的 bytes/M 相等。逐一改变十个中的一个字节、version/path，比较部署/M 或得到明确拒绝。逐一改变下游叶，M 字节不变但下游完整性阻止启动。拒绝只装到一部分、symlink、变化中的文件、跨层重复、编造 per-op digest 及 `M` 中包含活跃行、SQL 结果或 derived counter。
- 开事务前拒绝矩阵：错误安装身份、目录/围栏/期限漂移、旧进程持有 writer、Darwin unsupported seqpacket、两端 CLOEXEC、child 额外 FD、错误 sequence/capability/peer/request、重复 child/owner、错误 source presence，全程 zero DML；记录实际是否打开物理 DB。即使收到私有请求也没有普通 admission。
- 实锁及故障：两个进程以共享/独占真实争用，覆盖 counterpart acquire/release、lock identity replacement、异常结束。各阶段在首次业务写后、receipt insert 后、singleton CAS 后及 COMMIT 前 kill，独立连接确认完整前像。真实 COMMIT 后丢失 IPC reply，再开新父/child 和新连接，根据持久 receipt/counters 纯读回，历史步增量0，随后至多推进一次下一步。良好 stage no-transaction ACK 缓存与 fresh re-attest 分别检查。含非法 JSON/PK drift/old-key residue/无关字段变化以及 SQLite constraint 故障回滚的断言。
- 时间与数据：真实 monotonic/UTC/boot 形态，跨 boot 与同 boot 回退在确定性纯函数和隔离重启边界各验。DB catalog 和目录 FD，FILE/WAL/FULL/FK、epoch/bitmap/hash/counter、backup 读回、过程 PID/exit/FD 生命周期和 resource cleanup 单独记录。输出无 token、capability secret、用户业务数据、凭据。
- 最终 scope 回读：两套 fresh/legacy 结构目标，三个真 ADMIN、final bitmap3、public endpoint 未建立、provider 调用0、普通 Host 路径仍 closed。A2 和真实 F0 deployment/执行采用独立交接。Ruff、Pyright、针对修改文件的仓库覆盖规则及独立 H/M/L review。没有 review 或真实平台输入之前，汇报具体已验证切片与当前阻塞。

采用绝对路径引用以支持后续证据定位。当前只完成 source planning 与 A0 fixture 验证；未运行 A1 三段与有权 Host 写入。首个纯 preimage 实施项具备源码和独立向量边界，实际 activation 需上述补充合同、真实实现及现行 platform gate。
