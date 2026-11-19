# Host V3 RUN_CANCEL 完整回执容量修订计划

## 基线和冲突

主隔离树 clean HEAD deac261a639b99472a4dcda42b87c771edd572de、tree 48394dfc8cf10bdd2b8def80b555645194f20616。原设计 SHA‑256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81，DDL 1717b01c0043b1169fb747bf737572fcc4b0097c482d53d5b41acb3582935055，RUN contract 45c98ef0a95a560464f872223f4ac8f26395e1383f82a06a630f3b15db454375，A0/A1 archive 43cddee6ea2f3b181d86221362bcdc7cdaf7275557f436d65291996d389e949e。原 A0 JSON f7be862287cb188f6e00fa765c94b27f60a39e4f456834b6ad5fbc2fbcbfc2e0。

L1238 要求首次应用保存完整相邻前后 RunRecord，L900/L901/L1369/L1459 限现有 result65536、wrapper131072。原始 c07 在同一个原生 SQLite 和现有 codec 接受 65536、拒 65537；两条合法 RUN 行可组成 65908 和 140376 B。实证使用原注册、WAL/FULL/FK 及独立连接，原实验回滚，SHA‑256 da3d5b0b17e4e45bb7732c5b6604a55f49035a59c78ff2ae48f8df27c32e661a。紧缩现有 RUN 合法字段、裁剪/压缩/散列指针、读取当前行、增加旁表或把结果移到第二次提交都无法履行原契约。 [原业务](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1238>) [原 Body](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1369>) [实际拒绝](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/a2-run-visibility.DLc73A/a22-result-cap-proof.X8Fk5U/result.json>)

## 精确格式和上界

- 唯一扩展分支为 operation_id=RUN_CANCEL_REQUEST_V1、operation_version=1、operation_class=MUTATION、result_code=APPLIED。取消业务 payload 为 deterministic CBOR 五键 map {0:version,1:"FIRST_REQUEST_APPLIED",2:true,3:complete_pre_RunRecordV1,4:complete_post_RunRecordV1}。只复用已接受的 RUN map0..18 校验/编码。版本 1/2 同宽，测完整结果长度后按 ≤65536 用1，≥65537 用2；V2 限 65537..33688579 和 canonical prefix a50002。真正业务 codec 核对原 RUN、固定 tag/布尔、长度、最短头、每个字段和尾部。原历史结构短 payload（包括原一字节金样）保持结构接受集，无资格作为业务重放，后者必须通过已选 typed result 语义。
- 取消配对验证 pre/post 相同活跃状态、同一 run ID、pre NONE 且取消三列 null、post V1 完整 timestamp/reason/first request ID、相邻 row_version，原字段只变 key9/10/11/12/18。first APPLIED 的 post key9 必须是 27B 固定 UTC 文本 YYYY-MM-DDTHH:mm:ss.ffffffZ，返回/重放时须与原 receipt Body key101 的正整数 UTC 微秒完全对应，以整数微秒转换，不走浮点或当前时钟。前后原 metadata_json UTF8、error、其余原时间和 REAL bits 保持。真实持久物理根包含同一锁内读取的 exact20 字段，包括 visibility，公开结果仍保持19列。扩展结构验证 result key14=SHA256(完整原结果字节)，原 operation readback keys95..98 仍绑定真实 run/request/first request/post version；真实 replay 由 typed owner 校验对应行和原 request。其它 operation/版本/分支或短结果的 Body/Wrapper 原字节、103 键、原 body/wrapper digest domain、key7 request cap 32768、索引和历史 ordinal/epoch 都保持原合同。不要把 IDEMPOTENT/NO_ROW_CHANGED 的 A0 结构占位解释为当前实际写权限，原业务重放不再落单。
- 可同取最大的合法活跃 RUNNING 行，keys0/1/2/3/16 的 tstr256 各259 B，state8，keys5/6 各34，key7 null1，error key8 65541，key13 null1，PID/REAL/row_version 各9，metadata key17 16777221。pre keys9..12 分别1/1/1/5，post 为29/15/130/3。每行 map1+keys19，得 pre 16844190、post 16844359。result 外层固定30 B（map1+keys5+version1+tag22+true1），因此 **33688579 B**。最大 metadata 必须是真合法、保字节的16MiB JSON，error 为65536B 合法 TEXT，原 created/started 时间为32B 合法日期，新的 post cancel_requested_at 则只能由同一个 committed_at_utc_us 按 UTC 六位精度 Z 格式生成，27B TEXT 加2B CBOR 头为29B。原合法32B 表示仍属于已迁移历史/普通观察，不可作为新 FIRST_REQUEST_APPLIED 的时间证据。所有最大字段能合取。 [原十九列](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261120-host-v3-run-observation-r2.md:43>)
- eligible Body 的 map+键固定 2+182 B。keys0..16 的最大 scalar 宽度为 9,9,5,22,1,9,34,32771,34,9,9,34,34,8,34,5+result,34；keys17..94 原不适用78个 null；keys95..102 为 259,130,130,9,17,17,9,34。Body 上界 **33722507**，加原37 B wrapper 得 **33722544**，含原 key7 32768 B request 的头及字节。此结构上界不假设实际 typed request 均满32768。旧 Body/Wrapper min565/602、普通 wrapper cap131072 和索引非空与计数约束原样。各 receipt 按实测导出，无猜测长度。

## SQLite 继任目录

只替换现有 host_store_operation_receipts 的两个列 CHECK。以下精确语句替换原两行。user_version=3、列序、表名、索引、触发器、唯一约束、其他对象及 writer seed 全部保持：

    canonical_result_bytes BLOB NOT NULL CHECK (
        typeof(canonical_result_bytes)='blob' AND
        (length(canonical_result_bytes) BETWEEN 1 AND 65536 OR
         (operation_id='RUN_CANCEL_REQUEST_V1' COLLATE BINARY AND operation_version=1 AND
          operation_class='MUTATION' COLLATE BINARY AND result_code='APPLIED' COLLATE BINARY AND
          length(canonical_result_bytes) BETWEEN 65537 AND 33688579 AND
          substr(canonical_result_bytes,1,3)=X'A50002'))
    ),
    canonical_receipt_byte_count INTEGER NOT NULL CHECK (
        typeof(canonical_receipt_byte_count)='integer' AND
        ((length(canonical_result_bytes)<=65536 AND canonical_receipt_byte_count BETWEEN 602 AND 131072) OR
         (length(canonical_result_bytes)>65536 AND
          canonical_receipt_byte_count BETWEEN length(canonical_result_bytes)+1 AND 33722544))
    ),

SQLite 3.50.4 实际两个独立 :memory: 库及原有目录 oracle，独立对 sqlite_schema (type,name,tbl_name,sql) 的有序 compact ASCII JSON 复算，旧 c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750，继任 **b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626**，唯一变化的目录行是 (table,host_store_operation_receipts)。SQL 仅核结构包络，不能替代 Body/typed result 重算。现有 initialize/verify 选 successor 为 preactivation 恰一当前目录，保留空白 staging、user_version0、foreign keys、原事务/持有者条件。已持有合法 legacy 源的真实 owner 运用已审备份/暂存路线显式建立新目标。已经存在的 c07 V3，不论 seed 或激活，均不得自动 ALTER/rebuild/copy；发现即保留字节并拒绝新 profile，若确需迁移由另审离线 authority 认领并保住历史 catalog/M/receipts/archives。忽略旧 c07 并重标身份也属漂移。 [现有目录/暂存入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:803>)

此目录是未来真实 static schema/deployment/handler 及 bitmap→M→ReceiptFixtureRegistryV1(M)→完整 operation registry 的新输入。单独 digest/纯 test 不提供 M 或 runtime admission。原 A0 和 archive fixture 字节保留；新 operation-capacity 与 typed payload fixture 须交未来规范 fixture registry 做新摘要，不将其混入原文件并冒称旧身份。此版本明确修订 L1369/L1459 的范围例外，旧结构金样继续回归。

## Decoder、归档和容量

- Body encode/decode、wrapper、physical readback、archive 走同一 branch cap。读过并按 field spec 验证 keys3/4/5/13 后才有资格扩大 key15；读取 varlen 字段在 slice 前核 declared kind/size、绝对输入窗和 per-field cap。只对准确 eligible 及正确前缀开放扩展窗口，拒其它分支的 >65536 result、>131072 wrapper、伪造头和尾随。固定 wrapper 必须是实际 byte length；所有派生列重算。结构 owner 对扩展检查原 result SHA 及 prefix，typed result owner independently parse/validate 两条真实 RUN、对照 index IDs，保持模块职责。body/wrapper 的 hash 尽量增量处理，archive decoder 保持完整输入 view 和单个限定 wrapper，不再复制全段或让大 result 进入索引。 [现有 decoder](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:806>)
- 原 RUN_CANCEL kind3/identity map 不变。每条 R=len(actual wrapper)，I=sum(实际适用 index members)，OPEN writer 的相邻 CAS 取真实 sum；SEALED checkpoint=R+I+outer，四数组及 domain roots、序号、PREPARE 留位、65536 条、1 GiB 上限完全原样。旧/新短长回执可混在同段或跨段，独立核对原历史 archive bytes/hash 与 index payload 逐个一致。保留 602*n ≤R，n≤I≤1GiB，原 index129/146 下界诊断不作为通用 floor。
- OPEN 无 witness 的纯汇总入口保持旧 R≤min(1GiB,131072*n)。扩展 OPEN 必须来自同快照完整有序物理回执证据，即使合计恰落在旧边界内。复用现有 _projection_scan 校对 exact head、序号、count、R、I、oi/ti 与已核 prior，接受有界一次性 typed row iterable，保留旧 exact tuple API。成功只保留头/索引等短证据、所需 BEGIN 和单条大记录，实际条数和 1GiB 边界按流验证。未知调用者统计不能放宽容量。检查每个真实候选及按准确序号生成的 PREPARE 的实际长度；满则业务 DML 前 STOP，或由独立已存在 rotation owner 完成后重试。 [现有公式](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1475>) [现有 OPEN scan](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:2020>)

## 实施边界、实际验收与运行阻塞

拟实施写集为 dayu/host/host_store_schema.py、dayu/host/host_store_v3_operation_contracts.py、dayu/packaging/host_store_v3/receipt_archive.py，新 F0 预定测试 tests/application/test_host_run_cancel_request.py，现有 tests/application/test_host_store_v3_schema.py、tests/application/test_host_store_v3_operation_registry_reads.py 仅更新 exact current catalog goldens，及两份 dayu/host/README.md、tests/README.md。现有运行 handler 通过原 static catalog 常量读回新值，P0 入口和既有 JSON/CBOR/archives 均保持。与已在规划的 A2.2 typed cancel 合用唯一公开 RUN/result codec，禁止双写语义。真正 mutation owner 独立验收，应用前独立 plan review。

真实后继只允许唯一中心 Host broker 的同一个写 owner，在真实认证、已核 profile/M、受理连接和原 Session/恢复与 writer/run 顺序之下工作。在一个事务先精确辨别历史 semantic request，再锁中读取真实 run/expected state/version；首次预测整行结果、物理前后 roots、exact wrapper/count 及 PREPARE 余量，然后执行单次 run CAS、receipt INSERT、writer CAS 和同一 COMMIT。无另一表或另一提交。Same key+original bytes 原 live/sealed readback 返回首次完整结果，随后业务行变化不能污染它。换 bytes 拒绝，后续原因观察和 terminal 保持零写。真实 COMMIT ACK 丢失需经独立已核连接按原键确认原物理结果及状态。容量实验不提前宣称 CANCEL 已注册或能发真实请求。

控制器已用隔离 SQLite 的 projected 合成 CHECK/cap 对照原字节，实际 33688579B/实际 wrapper33690169B 可入；子实际 COMMIT 后无 ACK，新父只读看到 exact one post run/receipt；错误 op version/code/prefix、result cap+1/wrapper cap+1 均回滚。证据 SHA‑256 9158be16f7f9e87fb90822ca602e190e5c8ea88c78b033694474956ebe12e52a，探针 898f7d8784a6e2ea1e9f4ea91be8599fb567171b672306cf8bb24c96bcdc0fa7。该证明只负责物理承载与故障边界，无实际 operation/epoch/M 或 archive authority。 [最大原生候选](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/a2-run-visibility.DLc73A/cancel-result-v2-native.JOXiRj/result.json>)

分层 native 验收仅用合成独占 SQLite 与原 WAL/FULL/FK。复现原 c07 65536/65537 双侧证据；successor 正向 65536、65537、原大样本及同时达到 16MiB metadata + 64KiB error 的两条实际完整行。分别拒 result max+1、wrong version/op/class/outcome、错 prefix、短 result+宽 wrapper、malformed declaration、伪造计数。原 request32768 结构包络可验证，32769 拒绝，不把填充 request 当作已授权。独立连接分别验证两处结果/回执 size、单事务 CAS 三个故障切点回滚、真实结构 commit 后 ACK 丢失/重读。至少一个 mixed SEALED 段验证全 bytes/index/root、OPEN 实测、1GiB−1/exact/+1 和超旧 aggregate 无证明拒绝。原旧 fixture/c07 snapshot 只读不改；关闭暂存、无 PG/provider。Ruff、Pyright、单源 branch 覆盖、原 receipt/archive/RUN/P0 邻域及 exact 独立复审齐备。

普通已认证 RUN reader/canceller 与 L1334/1336 的私有 CUTOVER_ADMIN 是不同传输。Linux arm64 非 root 无网络实测 SOCK_SEQPACKET 可传 65536、131072 B，默认 SO_SNDBUF 212992 时 33688584 B 一整包 EMSGSIZE，证据 SHA‑256 963ef6ad89d024f6b41e5aecbd419666040d8e146dee9181f8ee59bbaad80966。另有同一最大逻辑 v2 合成结果接近该大小，不能从默认包上界推出其真传输资格。当前普通 transport 尚无产品实现。其独立规范须在 L1306 唯一公开 endpoint 选取实际 framing，覆盖完整结果33688579 和既有 observation 64MiB。若采用有界分片，固定总量、逐片尺寸/序号、request/operation/receipt/result SHA 与明确结束，完整通过前不交任何部分，断线超时以同 request 重恢复 live/SEALED 字节。实际受控平台必须验正上限、乱/重复/截断、尾随和 ACK 断线。维持私有 ADMIN 三阶段原 socket/边界和第一帧独审，不借 P0 的12B/CANONICAL JSON 或历史轮次 framing 确认新合同。发布阻塞需同时关闭实际权威取消 writer、普通 transport 可达、activation/registry 真源。 [Linux 报文探针](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/a2-run-visibility.DLc73A/cancel-transport-capacity.iXQjAm/result.json>) [普通入口](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1306>) [私有入口](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1334>)
