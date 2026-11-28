# Host Store V3 A1.3 实际操作注册目录与只读前置计划

## 原输入和首批范围

本版按 R1 独审的 M1、M2、M3、L1 修订。R1 初稿 SHA-256 `0621bc27e3b31da2fdf6d7a8840721b078fb89db6fa97e9371beef46d4de5078`，独审 SHA-256 `c687248afa3fde7a840d70ea36dfec960ae98957f95805544eeee8d2966afd62`。 [R1 冻结初稿](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/plan-20261119-host-v3-operation-registry-reads-r1.md>) [R1 独审记录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-plan-review-20261119-r1.md>)

- 首次物理观察为干净 `60055b98938e8ba2ef63313ba6026f65919a3f28` / tree `00a16e6aba748a04e105522958e96683cffe5605`。A1.4 接受后，正式 A1.3 实施基线重验为干净 HEAD `0e7332d939afa61094bfa315c29f58712c0e43d5` / tree `f2ac8702c9b3df8632858c17795bbb048338dcb9`。本次比较显示原 schema（`e1fa5a09a299cbebcb9af1fa0a9d971e9d5905dc192ef53653820738e9833f0d`）、围栏（`6f172f3127735d0df202c04c7cc8b3231d2aa461b92cb59f2209f870602b6e74`）和 P0 入口（`c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880`）不变，接受的 archive 源为 `43cddee6ea2f3b181d86221362bcdc7cdaf7275557f436d65291996d389e949e`。两个计划新源码路径在该树均缺席。设计 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`，已接受 A1 路线 `1183f2b202f54cbe6e62e28bfab17b311d4e4e983ca36d4994d890e2914943fa`。 [原操作目录](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1211>) [静态方案](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-activation.md:77>)
- 独立顺序和源清单 `operation-registry-required-order.json` SHA `8e4329e6f257833d646459954c0ff2743aa9f149a6722fc95f57fbecec26e018`。只验证顺序、身份和当前真实 owner 源，不提供静态 schema/handler identity 或完整 registry。 [闭合顺序独立清单](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/operation-registry-required-order.json>)
- 控制器 native preflight `a13-read-owner-physical-preflight.json` SHA `c8820d9fa6c8f37245a1f65ca270c176c8a2b2b6f4f3fb04ddcb1ced5b3cc64f`。SQLite 3.50.4、真实已接受规范共享围栏与同一只读事务内 catalog + 19 singleton 字段与类型完全读回，epoch0、M zero、DB 字节保持、临时根清理。资格仅为原代码物理证据。 [物理前置](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/a13-read-owner-physical-preflight.json>)

首批交付 **`SCHEMA_VERIFY_V3` + `WRITER_STATE_READ_V1` 两个真实只读处理单元、精确 wire payload、固定 44 项顺序和编译内置两项的差集检查**。真实 SQL 和只读行校验位于唯一未来 broker 的 canonical handler 文件，普通入口继续用 P0。成对 native 测试适用已存在 epoch0 staging 与合成探针的实际范围，不虚构 activation、operation registry、peer 签入、M 或 authority，也不改真实数据库。RUN 两项冻结候选 bytes 和缺口，由后继同 A2 可见性实际契约复审后接入；不能在此次代码报告登记成功。

当前不依赖 44 项可运行 SQL，也不产生部分 `static_schema_identity_sha256`、`static_handler_identity_sha256` 或完整 `M`；A1.3 分组进度与 A1 真实三段 ADMIN 的依赖结点保持明确。

## 首批完整实施合同

所有 payload 用最短 RFC8949 deterministic CBOR、精确 integer map keys、无多/缺/重/乱键、尾字节、indefinite、浮点代整数、隐式 coercion、未知 discriminator。读 request 只含固定版本，exact canonical bytes 由 caller 结合将来的外层 envelope 匹配 operation id 和已授予的 peer。每个 request 都恰为 3 字节。Schema 请求 `{0:3}` 的原字节是 `a10003`，Writer 请求 `{0:1}` 的原字节是 `a10001`。两字节截断、四字节尾随/非最短编码及跨操作混用均拒绝。response 上限 512 字节，依据两个固定结构与 64 位宽度机械核对。读没有持久 request/result bytes 或业务 receipt。任何非法接入在 SQLite open 前拒绝，由未来中心 registry 的 per-op 主机授权负责；此阶段不填补 peer/purpose/capability/build 或 replay scope 源表。

| Operation | Request | Response | 真实读 set 与副作用 |
| --- | --- | --- | --- |
| `SCHEMA_VERIFY_V3` version3 | `HostStoreSchemaVerifyRequestV3` map `{0:3}` | `HostStoreSchemaVerifyResponseV3` map `{0:3,1:3,2:bstr32(catalog_hash)}`，key1 SQLite user_version | 原 `verify_host_store_v3_catalog`，精确 `PRAGMA main.user_version` 和 `main.sqlite_schema`。无 DDL/epoch/receipt/CAS。 |
| `WRITER_STATE_READ_V1` version1 | `HostStoreWriterStateReadRequestV1` map `{0:1}` | `HostStoreWriterStateReadResponseV1` map `{0:1,1:WriterRecordV1}`，原19列 projection | `SELECT` 原19个列名、`main.host_store_writer_state WHERE singleton_id=1`，再用有界 singleton 形状验证检测缺失/重复。正常真实物理 schema 包含 PK/check；资格测试也覆盖异常 projection。无写。 |

`SCHEMA_VERIFY_V3` 不能直接返回固定 digest 而不执行真正 catalog 读回。复用实际 golden `da0047f565e8daa3906af65ed78120ec39e7ca7bb0e31385e901ec0ea42988d1` 和已有排序后的 catalog tuple 函数，已知 catalog 标识和未来静态 schema 摘要的作用不同。外层校验先行，读 handler 只解释当前同一 `BEGIN` 快照里的结果。现有 staging seed 验证会查看其他表，不能作为两个 operation 各自多出的 SQL 读集合。 两个入口都是中心 owner 内部的只读 catalog/writer projection。它们不具有完整 schema/启动准入的语义。 [catalog 源](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:780>)

`WriterRecordV1` 内 map 定序为：

| key | physical column | wire |
| --- | --- | --- |
| 0 | singleton_id | uint=1 |
| 1 | writer_epoch | nonnegative int64 |
| 2 | boot_id | bstr16 |
| 3 | last_committed_utc_us | uint 0..253402300799999999 |
| 4 | last_clock_monotonic_us | nonnegative int64 |
| 5 | last_transaction_sha256 | bstr32 |
| 6 | activation_manifest_sha256 | bstr32 |
| 7 | transform_bitmap | uint0..3 |
| 8 | defining_receipt_segment_id | null or positive int64 |
| 9 | defining_receipt_ordinal | null or positive int64 |
| 10 | defining_receipt_sha256 | null or bstr32 |
| 11 | active_segment_id | positive int64 |
| 12 | active_segment_first_receipt_ordinal | positive int64 |
| 13 | active_segment_receipt_count | uint0..65536 |
| 14 | active_segment_canonical_byte_count | uint0..1073741824 |
| 15 | active_segment_archive_index_byte_count | uint0..1073741824 |
| 16 | receipt_chain_head_sha256 | bstr32 |
| 17 | receipt_archive_root_sha256 | bstr32 |
| 18 | receipt_rotation_state | tstr `OPEN` or `ROTATING` |

native row 类型精确，禁止 bool 冒充 int，SHA SQLite lowerhex TEXT 转规范 bstr32，字节长度严格，定义 tuple 全 null 或全指定。epoch0 必须 byte-for-byte 原 seed：boot zero16、time0、last transaction/activation/head/archive zero32、bitmap0、无定义 tuple、active segment1/first1/所有计数0、OPEN。非空 writer 形状对照原 DDL，加 `active_first + active_count - 1 = writer_epoch`、`defining_ordinal ≤ writer_epoch` 检验。readback fields 仅代表观察值，实际已激活 writer 的静态前像、定义 receipt 和 durable chain 由未来 verified owner 同快照证明。未满足已获准链时不得用响应授予普通 Host 准入、设置 accepting 或给调用者写权限。 [十九列与 seed](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:611>)

私有 handler `_verify_schema_v3(connection, request)` 与 `_read_writer_state_v1(connection, request)` 只接唯一 owner 已有的只读事务。schema fence 和 DB identity 的持有与释放在该 owner，handler 不能创建或接受外部传来的连接/FD、替换路径、开启备用连接或动态执行 caller SQL。在首批代码不接生产 caller 的前提下，测试夹具按原 source scope/fence 建设独占合成布局，真实 `mode=ro`、`PRAGMA query_only=1`、有限读事务、writer epoch/root 和 physical root 双重读回。共享 held fence 与事务是实际机制；测试 fixture 不授予 live transport capability。达到的错误分支固定如下。请求 decoder 的长度、形状或版本失败为 `INVALID_REQUEST`，应在入口取得任何连接前结束。原 catalog verifier 的确定 `HostStoreSchemaError`（目录或 user_version 失配）为 `SCHEMA_DRIFT`。原 writer 选中行空、重复，或 19 列储存型别、注记与相邻约束失配，也为 `SCHEMA_DRIFT`。查询 `WHERE singleton_id=1 LIMIT 2` 的重复检测针对选中行，未来 owner 先在相同快照验证原 catalog，排除 off-schema 的其他 singleton ID。底层 SQLite 异常只经私有边界交给 owner，正式 owner 依实际 `sqlite_errorcode` 的基码 `SQLITE_BUSY` 或 `SQLITE_LOCKED`（包括扩展码）映射 `BUSY`，其余读取故障映射 `INTERNAL_INTEGRITY`。两条投影无临时 peer、重放冲突或 `COMMIT_UNKNOWN` 分支。对外诊断不携带数据库路径、SQL 参数或记录值。

### 后继中心 owner 的同快照准入

原设计 L1521 将“目录相同，但种子/定义证据不成立”判为 schema drift。后继中心 owner 的顺序固定为 authenticated per-op permission 在 SQLite open 前完成，取得同一代围栏和已绑定数据库后，在同一个 SQLite 读事务中完成 schema、seed/activation chain 的独立资格检查，最后才 dispatch 这两个私有投影。staging 分支须读取 `verify_host_store_v3_seed` 核对完整固定 epoch0、空新关系与精确 catalog，仍只用于 staging/admin 资格。正式分支须在同一 scope/generation 和同一读事务核对 exact catalog、singleton 合法形状、由实测已安装静态输入与实际 bitmap 独立重算的非零 `M`、经 downstream registry 验证的 live 或已封存 defining receipt、对应 segment/ordinal/receipt SHA、receipt key16 及 bitmap、链头/活跃计数和需要的 archive checkpoint。相同 catalog 的坏 seed、缺 defining receipt、错 M 或链不一致关闭 dispatch。当前两条投影既不自行打开后备库，也不在无实际链时返回任何准入结论。前置 native 证据只证明原生 scope、只读投影和零变更。 [原 schema/seed 条件](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1521>)

## RUN 读 ABI 候选、可见性与待解冲突

设计 L1240 的现行制约是 `RUN_LIST_V1` only `runs`，行完整、排序 `(created_at DESC,run_id ASC)`，同快照返回 count/row root/writer epoch/root；设计 L382 要求完整 physical 19 字段含 cancel lineage、first request id、row_version。A0 已接受接续方案 L32–36 则要求普通 RUN_READ 和三种 list 把 `created/v0 + escrow` 物理父隐藏，直到合法 publish，即使 unpromoted escrow 以后进入终态、隔离或回收留存也仍隐藏；明确提出把 `run_outcome_escrows` 加入这两个读集合。现有 `runs` 仅凭19列无法区分“普通 CREATED/v0”与“同形预留父”。现有 legacy readers 仅从 runs 读，旧状态枚举也缺 `outcome_pending_commit`。保留 runs-only 和直接 escrow JOIN 的两条源语义必须经独立 owner 决议，不能用兼容 fallback 或相同可见状态伪装一致。 [原 runs-only](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1240>) [已接受可见性要求](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-receipt-codec.md:30>) [旧读入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/run_registry.py:507>)

推荐在 A2 同步评审把 durable `PREPARATION|VISIBLE` 记录为 `runs` 层原子可见性，以保留原 runs-only。普通旧/新 run 默认为可见，同事务 NO_IO 占位标记 PREPARATION，已发布由真 PG CONSUMED 证明与 SQLite SEND_INTENT→COLLECTING、run CREATED/v0→RUNNING/v1、receipt/epoch CAS 同提交改变可见性。PREPARATION 不随 escrow 终态变可见；完整隐藏父清理需独立 exact authority。该方案要重审 19/20 行字段 projection、A0 可见性计划、static schema/DDL/backfill、receipt golden、read/code/owner 策略。替代方案是批准 A0 方案显式取代 L1240 对 RUN 两项仅 runs 的约束，冻结两个 needed business tables 和每 resolver 在同一 snapshot 的 join。首批不改表/状态，RUN 合同不加入 partial handler projection。

在该决议前，可以冻结以下 wire 候选用于 reviewer 对照既有合法输入。它们未获准运行：

- `RUN_READ_V1/EXACT_ID` 请求候选 `{0:1,1:"EXACT_ID",2:run_id}`，run_id 为已有 lookup 文本 UTF-8 1..256 无 NUL，既有随机 run ID、原 reserved ID 和可迁移旧合法 ID 都可精确读。响应 `{0:1,1:count,2:[RunRecordV1]或[],3:row_root_bstr32,4:observed_writer_epoch,5:observed_writer_root_bstr32}`。exact count0/1，隐藏和物理缺失都回逻辑 ABSENT，绝不区分或泄露 escrow。
- `RUN_LIST_V1` 精确 union 写 `{0:1,1:"FILTERED",2:session_id|null,3:RunState|null,4:service_type|null}`、`{0:1,1:"ACTIVE"}`、`{0:1,1:"ACTIVE_FOR_OWNER",2:owner_pid,3:owner_start|null,4:owner_boot|null}`。owner PID 正 uint63，start 候选为现有 REAL/Python binary64 的 big-endian bstr8（finite、非负、不转小数或 ticks），boot 是原 TEXT；process start 或 boot 任一侧 NULL 时该字段不参加比较，PID 仍严格相等，两个字段均非空必须精确相等。既有 `OwnerIdentity.matches` 是语义源。ACTIVE 仍使用已有 `ACTIVE_STATES` 收集运行中的 created/queued/running，治理 FILTERED/EXACT 能读未来 `outcome_pending_commit`，一般 orphan cleanup 不对其运行 CAS。是否将此新态加入普通 ACTIVE 需和所有 caller 逐个重新冻结。单次读取无进程检查或新时钟，owner identity 只是过滤值。 [原 owner 等值](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:178>) [状态和活跃集](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/contracts/run.py:73>)
- RUN_LIST 响应候选为与 RUN_READ 相同的六键 map，key2 是 count 相等的完整有序 rows。在同一 SQLite read snapshot 使用固定 SQL 和绑定参数，排序按原物理 TEXT `created_at COLLATE BINARY DESC,run_id COLLATE BINARY ASC`，不在返回后按客户端当地时间重排。相同时间、不同字节 ID 和 owner NULL 互相独立验证。writer epoch 与 receipt chain head 从中心的同快照 ledger observation 取得，列为共同 owner 基础读取，处理单元的 per-op business read set 仍由可见性决议冻结。
- `RunRecordV1` 原候选 map keys0..18 严格按 DDL 物理顺序：run_id、session_id、service_type、scene_name、state、created_at、started_at、completed_at、error_summary、cancel_requested_at、cancel_requested_reason、first_cancel_request_id、cancel_request_lineage、cancel_reason、owner_pid、owner_process_start_time、owner_boot_id、metadata_json、row_version。可空值要形状齐全，raw 时间保留资格内原带 zone 文本，metadata 保留完整物理 JSON 字节并用现有 `ExecutionDeliveryContext` 仅解析原语义。不得重写历史日期/metadata。cancel tuple 符合 NONE/V1/LEGACY_TERMINAL 原 DDL；首 request id 1..128，其他身份/错误/文档的物理已知上界源见 legacy preflight 256/65536/16MiB。若采用附加可见性列，重新评审完整 row wire 和 public 运维暴露范围，不默默藏入原 metadata。 [19 列 DDL](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:113>) [旧行界限](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_preflight.py:208>)
- 需同时封盘未给出的 row-root 与 `H(RUN_LIST_V1,variant,canonical filters,peer identity,observed epoch)` 逐字 preimage、空结果根、`RUN_READ` 与 `RUN_LIST` 的 peer 确切源、读帧最大 size/count、超界稳定错误与不得 silent truncate 的规则、owner REAL -0 的物理保真与同过滤语义规范、UTC 原样的 accepted grammar。L1240 明示 RUN_LIST peers 为 `HOST_RUNTIME|HOST_ADMIN|WORKER|SCHEDULER|CLI`，目的 `RUN_OBSERVE`、能力 `RUN_READ`、scope `READ_CURRENT_EPOCH`。要求每 role 的独立 installed unit label/build exact tuple、不能按相同 UID 接受或把 worker/APP client 混同，RUN_READ 是否同表作为待审选择。A0 persisted wrapper 的 32768/65536 上界属于真实 receipt，不能用来推断无 receipt 的读取 transport cap。合法无界旧列表与有界新接口之间需明确协议错误、范围或分页决议。任何 live/issued/active 场景在本阶段没有授权数据。

## 完整性检查和后继真实静态摘要

闭合目录顺序为 15 read、24 mutation、3 admin、2 broker-internal，独立 JSON 源报告锁定 44 个 ID。首批只冻结不可变 `HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1` 以及实际编译的 `SCHEMA_VERIFY_V3`、`WRITER_STATE_READ_V1` 两个 ID。只读 `missing_host_store_v3_operation_ids_v1() -> tuple[str, ...]` 无参数，按正式顺序返回内置名单的精确差集 42 项。需要检查重复、额外和 reorder 时，可用纯内部顺序检查供源码测试，输出仅为诊断。任何调用者输入的 ID、schema、symbol、body 或 projection rows 都不能进入正式身份发行路径。代码中不提供 READY、capability、registry digest、schema/handler identity 或任何 partial/full M 生成入口。全部 descriptor 各自实现并封盘后，由未来独立 complete-source checker 从真实已安装的 compiled artifacts 测量完整 44 项和授权元组，再按已批准的准确前像做两个静态摘要。 [静态前像原要求](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1188>)

完整前像只在全44形状冻结时确定。待 owner 确认的窄提案为两个独立域分别 length-frame canonical CBOR map：
- 静态 schema 继承实际原 DDL 目录 golden 和逐项 schema 身份（operation id/version、request 名/version/schema bytes 摘要、response 同字段）的固定数组。不能仅拿 catalog digest，当作独立部署真实 schema 摘要。
- 静态 handler 逐项编入原九元组 `(operation_id,version,request_schema,response_schema,handler_symbol,handler_body_sha256,read_table_set,write_table_set,fence_mode)`。必须先固定域、canonical field key、集合排序、runtime closure 内容和 body 序号，要求 unambiguous actual source extraction，覆盖真正 SQL/触发分支，不能从动态占位 callable、字符串 descriptor 或 AST symbol 名推导假 body。跨已冻结静态叶的依赖同时由原十叶 deployment 验证；不随意引入未计入 hash 的通用写 helper。
- 如需静态构建 readiness hash 比对，只能把完整候选 typed projection 与相同审查输入构造可重算证据。首批独立顺序 JSON 的 SHA 只标识该清单。测试核对不可变 ID 顺序、无参 ordered 差集与未提供任何身份或授权的生产接口。fixture/operator entropy、A0/A1.4 和当前 writer rows 继续留在 static M 的下游。

## 文件范围与验收

首批预计只写 canonical `dayu/host/host_store_v3_operation_contracts.py`、`dayu/packaging/host_store_v3/runtime_broker_handlers.py`、`tests/application/test_host_store_v3_operation_registry_reads.py`、`dayu/host/README.md`、`tests/README.md`。canonical handler 新文件被 setuptools 包入，另明确批准两个 P0 包测试 `tests/packaging/test_host_store_v3_package_distribution.py`、`tests/packaging/test_host_store_v3_runtime_broker.py` 的必要 exact path 增量。前者从现有作用域识别固定源角色，旧 predecessor 三文件不变，当前 Host 角色只加 canonical handler 文件。后者加强零 handler import/call 的 P0 验证。现有 `runtime_broker.py`、P0 console、HostStore 旧入口、任一 SQLite table、accepted fixtures、A1 static activation code 无修改。

- 独立编解码 exact bytes 与预案关键边界；19 列按数和类型逐一变异。包含缺行、重复、类型、全 null/真三元组、version/catalog 漂移、超界、0 seed 固定、尾随/非最短编码和两个 request 串换。独立逐字验证 `a10003`、`a10001` 且 2/4 字节输入均为 `INVALID_REQUEST`。原 catalog/选中 writer 行故障实现确定 `SCHEMA_DRIFT`，不套用通用 wire 分类。两个 read 汇总只生成相应 typed reply，不写 receipt、数据库页、rename、fence scope、catalog 或 writer epochs。
- native 合成文件采用实际原 staging、真实 fence、只读 sqlite3 事务。同步比较 writer/M/root、操作 receipts、所有 business 行与文件字节，rollback 和 close 即可释放。外挂独立 readonly verifier 读 identical。 SQLite authorizer 或实际只读连接证明阶段无写 DDL/DML。测试实际 two-component queries，分类测试对原近似 catalog 和 F0 legacy 入口保持拒绝。合成 epoch0 证据明确标识为 read-projection verification。
- P0 用现有 staged wheel 五步流程确认新增唯一模块与 installed bytes，原 console 仍 exact NOT_ACTIVATED，未启动真实 broker或构造假的 deployment receipt。
- 先独立 review 和精确 source freeze，Ruff/Pyright、原 Host 相邻回归、空 P0 独立 wheel、每文件覆盖率≥80与独立 code review H/M/L 0/0/0。RUN/A2、已获准 per-op owner 配置、其余 42 handlers、完整摘要、ADMIN 及启动留给后继有具体证据的任务。此次 native 不部署，不接 provider/PG，不请求活跃 Host authority。
