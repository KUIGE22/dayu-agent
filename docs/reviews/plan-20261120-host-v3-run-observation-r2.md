# Host Store V3 A2.1 RUN 只读操作计划 R2

## 基线和交付

R1 原稿 SHA `36000bce2be60a2b867c333c0f402e74353ae5fb8fe621b89f05e0e49fc81aa6`，独审 SHA `2d0ed579b04288d74920302777333dff8ffc39c4607ccde9d85dc26a01fb0774`，R1 开放 H/M/L 0/3/2。R2 处理 M1 窄 key 与 PK、M2 合并基线、M3 唯一 metadata parser 和 RUN 专用 bstr、L1 key11 双上界、L2 writer 形状边界，交独立复审复核结果。 [R1 复核](a21-run-observation-plan-review-r1-20261120.md)R2 合并基线分支 `codex/primary-host-v3-runtime-slot-20261119` 干净 HEAD `6cde564ee5caa7446fc8b8e58f1031e2788ff945`，tree `16d058ee630af03efbe558fade948ee3ff5bc0de`。A2.0 接受隔离 HEAD `2cb3977bbf56d7a9110a4620262b46f579e947c0`，tree `1b8e97075c3cfcc0244ecf8f99450f5091bc39df`，独审 SHA `f5d60611e354476850b1b888a315d06f4aaae9bd44f81d98a758d2696a4aa197`；五读接受实现 `02596a3be48345535f7b7246db98530ed708d3cd`，独审 SHA `636a8aea33eb74edae16bec7cf6c3fe034ccdaa19c024c097af184cab6a9ebc6`。原设计 SHA `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。实作先复核此 HEAD/tree 及合成 SHA。 [A2.0 验收](a20-code-review-final-20261120.md) [A2.0 行来源](plan-20261119-host-v3-run-visibility.md) [原 RUN_LIST](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1240>)

| 冻结文件或物理标识 | SHA-256 |
| --- | --- |
| dayu/host/host_store_schema.py | `1717b01c0043b1169fb747bf737572fcc4b0097c482d53d5b41acb3582935055` |
| 实际 SQLite V3 catalog | `c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750` |
| dayu/host/host_store_v3_operation_contracts.py | `427ab2bee7aaabb2b92dd768ea7d14103f0eb996a9faf1587a52484d76cf9c46` |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | `653e45fd8703e8289ec6a872cc684560c587abe4fbe95f42480aa5c1aa837cfc` |
| tests/application/test_host_store_v3_operation_registry_reads.py | `1953699f8522e9a6e90eeb9c988e29f177845a35d7b06e3abe4770d3c856910d` |
| tests/application/test_host_store_v3_observation_reads.py | `149a72f1f0fd63b6960d0a32379b5daf090c43d4c534a90654fe47eb77d7e536` |
| dayu/host/host_store_schema_fence.py | `6f172f3127735d0df202c04c7cc8b3231d2aa461b92cb59f2209f870602b6e74` |
| 已接受共享权限与 A1.3 owner 计划 | `1183f2b202f54cbe6e62e28bfab17b311d4e4e983ca36d4994d890e2914943fa` / `5b8197e15134fc7e25e50fd88868ac12ce97f88c25ce471324af8779e61f2ecd` |
| 已接受五读计划 | `b506814b9bc75b51638c06f3adc8f5371a44e38e3cafb178f693e94406153ec9` |
| dayu/host/run_registry.py | `1b6e7de83151ed77cf5988ef0d4904dc45cb324f6cce3f7115c26371643d9f9e` |
| dayu/host/host_store_legacy_preflight.py | `42fb4dd9f3692830e85715df0cf16afd77464c940b8c607712f1449f1b3154e8` |
| dayu/process_liveness.py | `8687d1971a4c7585416208a5d0e614865aa1f404d0ddabdab6a031f384f8810f` |
| dayu/contracts/run.py | `4bbae22fda99bbabacdfc272a6179117abd6be9af1737a3a871b7e1651279aae` |
| dayu/contracts/execution_metadata.py | `dd97a4c104ef74facb981ac8ebcb62ff72b1a6ec79d48719c270c1edf330a7cf` |

首批只实装两个同一 read snapshot 的编译处理单元 `RUN_READ_V1/EXACT_ID` 与 `RUN_LIST_V1/FILTERED|ACTIVE|ACTIVE_FOR_OWNER`，保留 P0 NOT_ACTIVATED。两条 operation 业务 read set 都为 `runs`。共同 owner 在同一个 SQLite read transaction 提取精确 writer epoch 和 receipt-chain head，随后执行业务投影。A2.0 物理 PREPARATION 记录永远不进入普通 RUN 查询结果。公开 RunRecordV1 精确 19 字段，内部物理观察是相同 19 项加三态列。真实启动、保护性写、escrow recovery、PG 和 provider 留在既定后继。

## 固定请求与响应

请求和响应采用最短 RFC8949 确定性 CBOR，只收 exact bytes 与整数键，拒多/少/复/乱序键、尾字节、indefinite、tags、未声明 discriminator、bool/浮点代 uint。bstr 使用 RUN 专用 reader 的逐字段 exact-width 方法：owner_start 8 字节、行根及 writer head 32 字节。既有五读 scalar 对未声明 bstr 的拒绝保持原状。输入判断必须先于任何 SQLite 读取，超限 `INVALID_REQUEST`。沿用五项观察既定预算，请求 ≤2048 bytes，语义 payload 响应 ≤67108864 bytes（64 MiB），列表最多4096 个已选完整行。任一总长度或已选数量超过返回 `INTERNAL_INTEGRITY`，无部分结果、silent truncate 或隐式分页。P0 cutover 私有报文的 64 KiB 与本业务 payload 不是同一通道，未来公开 transport 要另证明承载此上限或按正式契约引入分页。 [既有观察上限](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-observation-read-batch.md:14>)

| operation | 请求闭合定序与类型 |
| --- | --- |
| `RUN_READ_V1` | `{0:1,1:"EXACT_ID",2:run_id}` |
| `RUN_LIST_V1/FILTERED` | `{0:1,1:"FILTERED",2:session_id|null,3:state|null,4:service_type|null}` |
| `RUN_LIST_V1/ACTIVE` | `{0:1,1:"ACTIVE"}` |
| `RUN_LIST_V1/ACTIVE_FOR_OWNER` | `{0:1,1:"ACTIVE_FOR_OWNER",2:pid,3:owner_start|null,4:owner_boot|null}` |

真实文本标识按严格 UTF-8 字节 1..256、无 NUL，原写入或迁移允许的 unicode、空格和长历史 deterministic ID 原样。独立 FILTERED null 表示参数未指定，不等于 `session_id IS NULL`；非空值参与精确 SQLite BINARY 等值。state 仅七个现有 enum 值和 `outcome_pending_commit`；新状态仅加到本读契约的 closed type，原 legacy RunState、状态机和普通 ACTIVE 集保持原现状。pid 为原正 int64；owner_start 为 bstr8，大端 `struct.pack(">d", original_binary64)`，解码后要求 finite、`>=0`，禁 CBOR float、decimal 字符串和 ticks。两个符号零均可携带并回显原 bits，按现有数字等值比较相等，request canonical bytes 仍分别区分实际编码。owner_boot 为原 nullable TEXT。 [原枚举](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/contracts/run.py:25>) [OwnerIdentity.matches](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:178>)

两个响应使用同一六键 envelope `{0:1,1:count,2:[RunRecordV1...],3:public_row_root_bstr32,4:observed_writer_epoch,5:observed_writer_root_bstr32}`。RunReadResponse count 0/1，RunListResponse 0..4096，必须等于数组长度。外部请求/回复 operation id 仍由未来 authenticated envelope 绑定，这两个 reply 的交集 payload 在纯 codec 层是预期的相同字节形状。epoch 是 exact nonnegative int64，shape `epoch=0` 要求头值 zero32。row root 与 epoch/root 独立。逻辑缺失与 PREPARATION 的同快照结果逐字相同，不泄露原因。一个合法 hidden commit 可能推进 writer 观测，但不能改变同一普通结果 row root。

## 精确行列与旧值保真

公开 RunRecordV1 map 键0..18 严格如下，SQLite private physical record 另在 key19 携带 `HostStoreRunVisibilityV1` 对应 literal TEXT。把 private 类型放在真正读取它的 handler/contract 范围，所有成功返回值从 exact 20 原列验证后投影到公开类型，普通 wire 永不使用 key19。

| 键 | 原列 | 类型与限额 |
| --- | --- | --- |
| 0 | run_id | 非空 ID tstr 1..256 |
| 1 | session_id | nullable ID |
| 2 | service_type | 非空 ID |
| 3 | scene_name | nullable ID |
| 4 | state | 现有 created/queued/running/succeeded/failed/cancelled/unsettled 与 outcome_pending_commit |
| 5 | created_at | 原带时区的时间 tstr |
| 6 | started_at | nullable 原时间 |
| 7 | completed_at | nullable 原时间 |
| 8 | error_summary | nullable tstr 0..65536，保留原字节及 UTF-8 合法控制字符 |
| 9 | cancel_requested_at | nullable 原时间 |
| 10 | cancel_requested_reason | nullable user_cancelled/timeout |
| 11 | first_cancel_request_id | nullable ID，无 NUL，canonical UTF8 1..128 bytes，同时原生 SQLite BLOB 宽度 1..128 |
| 12 | cancel_request_lineage | NONE/V1/LEGACY_TERMINAL |
| 13 | cancel_reason | nullable user_cancelled/timeout |
| 14 | owner_pid | 原 positive int64 |
| 15 | owner_process_start_time | nullable exact fetched binary64 bstr8，有限非负 |
| 16 | owner_boot_id | nullable ID |
| 17 | metadata_json | 原 SQLite TEXT 转严格 UTF-8 tstr，2..16777216 bytes |
| 18 | row_version | nonnegative int64 |
| 19（仅物理） | run_visibility | ORDINARY/PREPARATION/OUTCOME_VISIBLE |

沿用旧准入的时间 grammar `YYYY-MM-DDTHH:mm:ss[.1..6](Z|±hh:mm)`，ASCII 最多32 bytes；先验证完整 grammar 和有效 date/clock/zone，原 ISO 字符串、精度、偏移、Z 与 +00:00 原样写入 wire 和根。排序直接用 SQLite 原文，不根据 datetime 重排。状态和时间约束保留已准入值：terminal 四态必有 completed，非 terminal 无 completed；running/failed/outcome_pending_commit 有 started，created/queued 无 started；succeeded/cancelled/unsettled 可缺 started。检查 `started≥created`、`completed≥started or created` 及 `cancel_requested≥created`、有 completed 时 `cancel_requested≤completed`。跨 offset 比较 aware datetime，原始字面仍保留。解析不能假装当前时钟。 [旧实际语义代码](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_legacy_preflight.py:325>)

取消 tuple 按真实 V3 DDL，NONE 的 requested time/reason/first ID 都 null，V1 三个都非空，LEGACY_TERMINAL 两个原列有值且 first ID null、只能在 terminal。V1 active 取消属于合法原生形状；PRE_RUN_CANCEL 复制的 legacy CANCELLED/NONE 可缺 cancel_reason，不能用仅针对特定旧前像的 blanket validator 拒绝。非 cancelled 行的 cancel_reason 必须 null；当 cancelled 且 lineage=V1 或 LEGACY_TERMINAL 时不额外猜测已遗留的原因字段、更不重写 reason，任何真实非空值必须属于原 enum。受理后的 physical OUTCOME_VISIBLE 要 row_version>0 并非 created，outcome_pending_commit 要 OUTCOME_VISIBLE。不要对读取中的其它状态追加推测性 CAS 或“修复”。

metadata 用唯一现有 bounded JSON parser。在允许代码变更内把 `_single_json_record`、`_reject_json_number`、`_checked_delivery_pairs`、`_read_delivery_metadata` 及其私有常量/类型从 handler 移入 canonical contracts 模块。保留原 Session/Pending 入口调用同一函数与原投影和接受集，不新增 reverse import、第二 parser 或兼容 shim。RUN public encoder 和 decoder 均先检查 raw TEXT UTF8 2..16MiB 再调用共用 parser 验证；handler 调的是同一 contracts 层编码。检查严格 UTF8、唯一一层对象、八个闭合集合、七个已规范非空字符串和 filtered 真 bool，无未知/重键（包括转义同键）/null/numeric/数组/任意嵌套/孤代理。仍输出原 tstr，保持空格、键序和历史转义，禁转为八键 JSON projection 或重新 dump。同样用 `struct.pack` 保留从 SQLite 实读的 REAL bits，SQLite 若在落盘前规范化 -0，只报告实际读到的 bits。 [旧 metadata 所有者](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/contracts/execution_metadata.py:43>)

key11 的物理 128 与 public UTF8 128 是两个限制的交集。native SQL 对该列使用 128，而非 UTF16×2 的保护，其余 TEXT 按各列 factor。SQLite UTF16 里 64 个汉字可正好 native128 但 UTF8192，拒 public；128 个 ASCII 可为 wire128 但 native256，由原 DDL 拒绝。原迁移的 first id 永远 NULL，不裁剪任何已迁移旧数据，后续新 V1 create 也必须满足交集。

## 物理读取和同快照观测

- 私有桥建议 `_read_run_v1(connection, request) -> bytes`、`_list_runs_v1(connection, request) -> bytes`。从 exact nominal request 及同模块共享 request 预校验起步，收到异常对象亦在 connection 前拒绝。中心 owner 已有 mode=ro、query_only=1、BEGIN、真实 shared schema generation fence 和原 DB identity。桥自身复用 `_ensure_read_snapshot`，都不打开其它连接、获得锁、提交/回滚或创建资源。
- 桥在 dispatch 前用现有 `_read_writer_state_v1(connection, HostStoreWriterStateReadRequestV1()).writer` 一次读同 connection 的原 19 列 singleton（`WHERE singleton_id=1 LIMIT 2`，复用完整 seed/physical checks），提取 `writer_epoch, receipt_chain_head_sha256`。这是本私有桥首次持久数据读取的共同观察。若中心 owner 已执行 main SELECT，沿用其已钉住的 snapshot，否则本次 SELECT 钉住它。只复用原 writer 行验证器的 19 列及其 epoch0 精确形状/非零 epoch 约束，不把它当作 catalog、空 seed 或 activation chain 的验证；不采用 last_transaction、archive root、activation M、当前时钟或候选调用者值。随后用同 connection 的既有 `_snapshot_encoding` 读 native `PRAGMA main.encoding`。业务函数 `_select_run_rows` 与有界 count 查询只访问 `main.runs`，共同 observation 与业务列分别在原生 authorizer 验证。没有第二连接、回调、外部传入 observation 或独立缓存。完整 read-scope 证据由未来中央 owner 在同快照预先证明，当前 handler 仍无 activation authority。 [原 WriterReader](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/runtime_broker_handlers.py:70>)
- 共同业务谓词 `r.run_visibility IS NOT 'PREPARATION' COLLATE BINARY`，故合法隐藏行不被 materialize，不以 escrow 当前状态决定。exact key `r.run_id COLLATE BINARY=?`；FILTERED 各值非 null 才加对应固定等值条件（固定 kind 致不含 caller SQL identifier），ACTIVE 两支固定 `r.state IN ('created','queued','running')`。OWNER 先加 exact `r.owner_pid=?`，并在同一个 SQL 选中集增加 `(r.owner_process_start_time IS NULL OR ? IS NULL OR r.owner_process_start_time=?)`，以及相同 boot null 分支和 BINARY TEXT 等值。仅对有效 SQLite 原生 REAL/TEXT 值两条 SQL 关系等价于 `OwnerIdentity.matches`，对返回的每条合法 owner 再调用实际 `matches` 复核，分歧 Schema drift。必须在 match 后才计数/限额。不能把 coarse 的前4097条误作所有权完整结果。NULL/未知可见性若在实际 selected 结果内，strict projection 判为 drift，不沉默当隐藏。
- 明确分为 count、原生窄 key sort 和 PK 补全。先用 `SELECT COUNT(*) FROM (SELECT 1 FROM main.runs AS r WHERE <fixed predicates> LIMIT 4097)`；EXACT_ID 同结构 LIMIT 2。超限时尚未读取 payload 或排序键。三阶段用相同固定 WHERE 和参数，且都在 writer 观测所在的同一 snapshot，没有重开或跨事务。
- 排序 cursor 只输出 run_id 和 created_at 的两段有界 native BLOB。定义 `valid_id = typeof(r.run_id)='text' AND length(CAST(r.run_id AS BLOB))<={256×factor}`，`valid_time` 同式给 created_at 32 上限，原生 UTF8 factor1，UTF16LE/BE factor2。SELECT `CASE WHEN valid_id THEN CAST(r.run_id AS BLOB) END, CASE WHEN valid_time THEN CAST(r.created_at AS BLOB) END`。ORDER BY `CASE WHEN valid_time THEN r.created_at END COLLATE BINARY DESC, CASE WHEN valid_id THEN r.run_id END COLLATE BINARY ASC`。守卫只影响坏值，不改变合法原生顺序。坏类型或原生越界仍计入选中总数，以 NULL sentinel 拒绝；应用再拒非法或非最短原生编码、最终 UTF8 超界和日期 grammar 错。COUNT 已固定 n≤4096，排序 SQL 不再加 LIMIT。实际游标少/多读均拒，不能以 Python Unicode/UTF8/datetime 重排。真实 UTF16LE BINARY tie order 与 UTF8 可不同。
- 另一游标逐键 `SELECT <20 列有界物理投影> FROM main.runs AS r INDEXED BY sqlite_autoindex_runs_1 WHERE r.run_id COLLATE BINARY=? AND <same fixed predicates> LIMIT 2`。exact PK 对 lookup 中 run_id/created_at 和排序得到的两原值，缺行、重复或漂移都为 SCHEMA_DRIFT。原生索引名由 c07 catalog 验出。禁止 full payload SELECT ORDER BY 或大 IN join。TEXT 仍用已接受 `_observed_text_selection` / `_read_physical_texts` typed BLOB/length/factor，先于 Python 截于字段合法界并重测 UTF8。三个非 TEXT 列检查原生 storage class 和 exactly typed int/float/null，不做数字 coercion。保持单行物理 payload 和规范输出预算，排序阶段始终无 metadata/完整投影。
- SQLite 3.50.4 三种 encoding 走原 c07 DDL 的独立 EXPLAIN。无过滤业务 cursor `Column` 访问主 `runs` 页只 cid0/5/19（run_id/created_at/visibility）；带过滤分支只再访问许可的固定过滤器列。EQP 为 `SCAN r; USE TEMP B-TREE FOR ORDER BY`，实际 `SorterOpen P2=5,P4=k(2,-B,B)`、`MakeRecord P2=4`、`SorterInsert P4=4`，证明仅两排序键和两原限长输出。PK 补全 EQP 为 `SEARCH r USING INDEX sqlite_autoindex_runs_1 (run_id=?)`，无 sorter。集成测试在该 SQLite 版本对 actual production SQL 断言排序器来源列/宽度和索引，其他版本核对相同资源合同，不将 opcode 位置变成产品运行资格。 [原生 EXPLAIN](a21-r2-native-order-proof.json) [独立探针](a21-r2-native-order-probe.py)
- 纯 response codec 验 count、唯一 run_id、日期原文 ASCII 非升序和准确 root。同时间因 response 没有 native encoding，只能验证 root 约束字节顺序，真实 SQLite PK tie-break 是真源。
- 底层 SQLite BUSY/LOCKED 或 native I/O 保持同 A1.3 私有异常原样交 owner；raw 值、类型、状态、语义、协议响应或 writer observation shape 漂移走 `SCHEMA_DRIFT`，数量/总 response cap `INTERNAL_INTEGRITY`，调用方 malformed request `INVALID_REQUEST`。任何错误不返回部分主体、原 SQL 参数或 row 值。可预见的 native 编码、JSON 及日历坏值必须转成稳定错误，不暴露 ValueError traceback。

## 根、发布权限和具体字节

设 `A` 为 key2 同一完整定长 rows array 字节，`n` 为其条数。唯一公开根为：

```text
SHA256(ASCII("DAYU_HOST_STORE_RUN_PUBLIC_ROWS_V1") || NUL || u64be(n) || u64be(len(A)) || A)
```

计算时只包含精确 public 19-key maps，完全不包含 epoch/peer/private key19。处理整包用有界 buffer 写实际 canonical rows，只保留下一个行对象、实际 byte count 和 bounded ID 去重集合，待根和全部 footer 写入后才交完整 bytes。用 memoryview 或 bounded measure 避免为 root 另拼整个数组。codec decode 原 spans 校验 hash、count、边界和没有 trailing。未来 20-field 物理根按同一 framing 但固定域 `DAYU_HOST_STORE_RUN_PHYSICAL_ROWS_V1`，每个 map 加原 ENUM tstr key19，物理排序与成员范围由未来各实际 mutation owner 冻结。A2.1 不产出物理 mutation root API、预制通用写前像或新的公开字段。

公开响应绑定实际 peer 与 operation envelope 是后续启动准入。目录合同中两个操作对齐原 RUN_LIST 矩阵，允许类严格 `HOST_RUNTIME|HOST_ADMIN|WORKER|SCHEDULER|CLI`，共同 `RUN_OBSERVE/RUN_READ/READ_CURRENT_EPOCH`。到生产 socket 前需要按原已安装 caller unit/build 逐一冻结真实角色、签入和连接生成。不得由 app 请求声称同 UID 资格或由本阶段 test 传入一个“授权”对象。后继 read observation key 预像冻结为：
`SHA256(ASCII("DAYU_HOST_STORE_RUN_READ_OBSERVATION_KEY_V1") || NUL || u64be(len(B)) || B)`，其中 `B={0:1,1:exact operation id tstr,2:exact canonical request bstr,3:broker-attested-peer-binding bstr32,4:observed_writer_epoch}`。key3 的实际 producer 完整身份要与最终普通 peer handshake 同步批准，当前没有真实该值且不编造。A2.1 不持久化 semantic/read receipt 或 cache。每次观察当前快照，epoch 变更即新观察。

独立 stdlib 字节锚点供审查。EXACT_ID/run_a = `a30001016845584143545f4944026572756e5f61`，ACTIVE = `a200010166414354495645`，FILTERED/all-null = `a50001016846494c544552454402f603f604f6`，ACTIVE_FOR_OWNER pid42/null/null = `a5000101704143544956455f464f525f4f574e455202182a03f604f6`。空行数组 `80`，公开根 `242a835d8c261f630b5154c4bfd37e0fdaad9ff14367d7d73355ca762180fe39`。合成首行 `run_a/null/prompt/null/created/2026-01-02T03:04:05.100+08:00`，key6..11 全 null、key12 NONE、key13 null、key14 pid42、key15 `8000000000000000`、key16 null、key17 原 `{ "chat_key": "合成" }`、key18=0，原 row125 bytes。其一行 root `779df2b79c1fd6b24f788ccf754778304c28b30c945f59572648804ab7545a5e`，epoch1/head ab×32 的响应204 bytes，SHA `5a7ae11866e699e47cd94901c96fe9d1b150d31854c6bb7268c020808a2c7825`。同形 key19 ORDINARY/ PREPARATION 的独立物理根分别 `a4999f4ef4cf2407e890267f46dafbe7705368f782129702b3e7559d3ec55359` / `d9921aa9f7c2786d9d018b732a478923a62462f2862784a7af5bb9e3b8bd8d03`，只用于分域选择诊断，未经物理库插入。

## 文件与验收

- 批准写集建议仅 `dayu/host/host_store_v3_operation_contracts.py`、`dayu/packaging/host_store_v3/runtime_broker_handlers.py`、新 `tests/application/test_host_store_v3_run_observation.py`、当前 `tests/application/test_host_store_v3_operation_registry_reads.py` 的真实 compiled 缺项断言、`dayu/host/README.md` 与 `tests/README.md`。合并基线已有 7 项实际读，增加两个已实装 RUN ID。目录顺序不变，按原顺序与精确九项已实装集合核对真实剩余35项。A1.3 同名辅助按实际接受源码复用扩展，禁止自己新建并行 wire/OPA codec。无 schema 改动、新部署 package、原 legacy SQL、活跃 RunState enum 补丁、运行启动、普通 mutation、PG。
- Native 合成原 c07/WAL FULL/FK、真实 shared generation fence、同一 mode=ro query_only BEGIN 下，经真实私有桥运行四种 request。原普通 CREATED/v0（旧12、旧32、原 unicode/空格/256 bytes）、自然等时排序、native owner NULL 矩阵、普通活跃含 V1 取消、LEGACY_TERMINAL 保持 first ID/null、pre-cancel lineage NONE/无 cancel reason 都实际保留。用真实 FK/trigger 走合成 PREPARATION→OUTCOME_VISIBLE 后观察 running 和 outcome_pending_commit；隐藏经过 NO_IO、terminal/隔离及 escrow-only purge 都等物理缺失。现有 keeper cleanup 不动。授权 runtime 和保护性 mutation 另验收。
- Native UTF-8/UTF16LE/UTF16BE 下 exact tie-order 实测和正/负零 REAL bits、有效 subnormal/native roundtrip、带 offset 同 instant 的不同排序、malformed 原 TEXT Blob 或超界 UTF-8、独立 JSON spelling、重复键和 surrogate 测试。row wire 19列逐条 change + count/domain/root 倒置、截断、排序、重复/失配、float/integer 类型冒充，证明能到特定拒绝路径。相同时刻 UTF16 的实际 PK 排序与 UTF-8 不同的向量必须选得出分歧。
- 4096/4097 已选行，OWNER 粗匹配多但最终少于上限；单行 true 16MiB metadata、aggregate cap−1/equal/+1，真实 native Blob 前置护栏与 wire cap，assert client 不收到 prefix。独立 old WAL reader 在 common writer observation 钉住后，第二个真实 SQLite 连接在同一合成事务更新 run rows 和 shape-valid writer，从 epoch1/head `11×32` 推到 epoch2/head `22×32`。合成固定 boot、UTC 1→2、monotonic 1→2、定义 segment1/ordinal1、活动 segment 首序1，count1→2、合法总字节计数与原非零 manifest。两连接经真实十九列校验，原 query 返回完整旧 writer+rows，新 reader 返回完整新 writer+rows，交叉混搭拒绝。诊断不据此声称真实 activation 或 receipt chain。authorizer 实查整个 request 共同 writer read 仅1次和业务 count/窄 key sort/PK payload only runs；actual SQL EXPLAIN 验排序列边界和 PK 索引；超长 key/time 须 fail closed；禁止真实 clock、打开 DB、DDL/DML/receipt、SQLite row/页改变。若使用 callback 让测试插入并发切点，callback 只位于测试真正 SQL spy，不进生产 handler。
- exact pins 后运行五读与 A2.0/P0/A0/A1.4/legacy 相邻回归、Ruff、Pyright、两新手段覆盖≥80%、原生仓储保真和独立 H/M/L 关闭。正式 RUN startup 继续缺真实 peer matrix、中央 owner 和已激活链，本次没有模拟其通过。
