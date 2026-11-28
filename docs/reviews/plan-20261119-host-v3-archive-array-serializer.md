# Host Store V3 A1.4 归档数组与段根序列化计划

## 冻结输入与实施边界

- 完整设计 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`，执行合同为 L1465–1473，members 还消费 L1459、1461、1463。L1188、1207–1211 与 HX-267/303/375 提供生命周期和读回语义。 [固定 map 与四域](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1467>) [容量](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1469>) [物理与历史边界](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1473>)
- 隔离源码初次取证于干净 HEAD `cb8ff6ed00984ab4b66540f70af999b87fcaabbd`，tree `db6fa0fa7ff022bd6c69cf1938d2e5de4c6fd2ea`。已观察同一根上 A1.1 与 A1.2 的干净合成 HEAD `60055b98938e8ba2ef63313ba6026f65919a3f28` / tree `00a16e6aba748a04e105522958e96683cffe5605`。后者拟作为实施基线，交付前重核。原 A0 帧计划 SHA `abe60f019c4c12e6d5cdc4cb1a334b6c1e282eb8bb22546dfb726d685f9f4cb4`，接受的 codec SHA `499fe5681ce8b3ca7a89ffd89a3c82bf29db48c35f15515998c01f52a4953fe6`，操作回执 JSON `f7be862287cb188f6e00fa765c94b27f60a39e4f456834b6ad5fbc2fbcbfc2e0`、CBOR `4ddfc554efea4f7501be4c4ac0dc7d54773c2c206032b015537b108decd041c6`。两树对应 A0 输入相同。 [A0 codec](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:896>) [A0 计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/plan-20261119-host-v3-receipt-codec.md>)
- 初始独立向量 `archive-initial-independent-vectors.json` SHA `41b80d60e4e561b52386526ef785ca60561315e3915bce563174be8312c2381f`。两条独立合成单回执段的编码是 RUN_CREATE 928 bytes、clear BEGIN 1598 bytes，分别占数组计数 (1,1,0,0) 与 (1,1,1,1)。还含四个空根与十个 array header。单成员样本尚不能确定排序、重复、链与跨段 BEGIN，向量仅作第一轮独立比对输入。 [独立初始向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/archive-initial-independent-vectors.json>)

- 三份独立扩充与各自证据已冻结。同段 BEGIN/FAIL 和跨段 BEGIN→FAIL 的 JSON SHA `246a79a9a0f95b4441011dbce9c2f4bfb5a64099d68a5ad5db15aef3a615bc59`。因实际旧库回读测试回滚后 seed 不变，证据范围为字节和原 DDL 形状。混合索引排序 JSON SHA `f92c329143117c79a9310f3fa476425e3af9980deca6ffd9bd8a854b6dddbdf5`，较长的 CLEAR kind1 排于较短且 receipt 先出现的 RUN_CANCEL kind3。容量 JSON SHA `972f37bd0e49592ed0c7dfce7b36afe2e1dd7b7190d753b159349022fbb5ac4f` 含真实 A0 渲染普通与 PREPARE 字节，聚合合成总量 1GiB−1/精确/+1 对应 max-fit 1/1/0。 [链向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/archive-chain-independent-vectors.json>) [原 DDL 资格](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/archive-chain-physical-qualification.log>) [排序向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/archive-order-independent-vectors.json>) [容量向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-v3-activation-a1.Q6Z5Za/archive-capacity-arithmetic-qualification.json>)

目标是扩充现有唯一 `HostStoreReceiptArchiveSerializerV1`，纯内存编解码归档段、计算计数和容量、核对由后继 owner 提供的持久 chain/checkpoint 与跨段 BEGIN。此阶段不打开路径、SQLite、归档或 socket，不创建 archive filesystem、pending、quarantine、backup、segment row 或 live writer。后继 `ReceiptFixtureRegistryV1(M)`、完整 per-operation maxima、PREPARE/FINALIZE handler、真实 lock 和 restart qualification 逐项等各自合同封盘。P0、static M、数据模型与包文件集合维持原身份。

精确建议写集如下。实施前独立 plan review 与 Controller allowlist 封盘。同期交付不改 canonical design、A0 JSON/CBOR、任何静态叶、P0 测试/发行合同或 SQLite DDL。

- `dayu/packaging/host_store_v3/receipt_archive.py`。
- `tests/application/test_host_store_v3_receipt_archive.py`，保留所有 A0 回归并加入段、链、容量测试。
- `tests/fixtures/host_store_v3/archive_arrays_and_roots_v3.json` 与 `.cbor`。独立生成器和阶段性 proof 留在外部证据目录。
- `tests/README.md` 对应测试说明。当前无独立包装 README需要扩写。

## 精确字节和校验顺序

外层只编码如下 12 对整数键，使用 RFC8949 最短确定性 CBOR。各前缀值和 hash 是精确 bytes。对物理段，segment_id、first/last 为正 int64，count 为1..65536，`last = first + count - 1`。预计值来自已绑定链和完整 typed receipts。

| key | 合同 |
| --- | --- |
| 0 | tstr `HOST_STORE_RECEIPT_ARCHIVE_V1`，29 bytes |
| 1 | segment id，bstr8 unsigned BE |
| 2 | first global receipt ordinal，bstr8 unsigned BE |
| 3 | last global receipt ordinal，bstr8 unsigned BE |
| 4 | receipt count，bstr4 unsigned BE |
| 5 | receipts array root，bstr32 |
| 6 | prior segment root，bstr32 |
| 7 | 本段 root，bstr32 |
| 8 | ordered complete A0 receipt wrapper maps，嵌入 CBOR map |
| 9 | 每条 wrapper 的一个 identity member map |
| 10 | 适用的 closed union map，CLEAR_STAGE、EXTERNAL_STATE 或 RUN_CANCEL，仅选一种 |
| 11 | 适用的 status member map，BEGIN、FAIL、REPAIR 或 COMPLETE，每条至多一个 |

复用 A0 `encode_receipt`、`decode_receipt`、`index_members`、`measure_index_bytes`、`read_physical_row` 与不可变 `HostStoreOperationReceiptBodyV1` / `HostStoreOperationReceiptV1` / `HostStoreReceiptIndexMembersV1`。沿用 A0 读器、`_Key`、头和 scalar 基本编码。段解析可共用一个私有 wrapper 节点读取器：body 定序读取一次并验证固定外封装、长度和 hash，单回执 public decode 继续拒绝尾随字节，段读器只消费一个有边界 wrapper。避免引入接受任意 JSON、generic CBOR、tags、float/bool、indefinite、未声明 map 或可返回 raw 未核验 member 的反序列化器。保留 A0 原错误、所有字段字节与派生列排除约束。索引从 A0 已验证 wrappers 逐条重新生成，再执行冻结的排序和唯一性约束。解码的 keys9..11 同时核对类型、项数、顺序与全数组字节。拒绝通过仅 hash 相等、单边 size、额外 bstr 包装、外层 map tombstone 或新到达 receipt 填补。 [A0 三成员派生入口](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:973>)

四域依 key8..11 闭合，均以原 ASCII + NUL 开头。记 `A` 为 definite array header 加按序完整 member bytes，`n` 是该 array 的 items 数。唯一根为 `SHA256(domain || u64be(n) || u64be(len(A)) || A)`，空数组 `A=0x80`、n=0、len=1。四个 domain 必须逐字核对：

```text
DAYU_HOST_STORE_ARCHIVE_RECEIPTS_ARRAY_ROOT_V1
DAYU_HOST_STORE_ARCHIVE_IDENTITY_INDEX_ARRAY_ROOT_V1
DAYU_HOST_STORE_ARCHIVE_OPERATION_READBACK_ARRAY_ROOT_V1
DAYU_HOST_STORE_ARCHIVE_STATUS_TOKEN_ARRAY_ROOT_V1
```

段根 map 严格八对 `{0:outer0,1:outer1,2:outer2,3:outer3,4:outer4,5:outer5,6:outer6,8:{0:[n8,r8],1:[n9,r9],2:[n10,r10],3:[n11,r11]}}`。键 0..6 与真实 outer 字节相同，内对前项为最短 CBOR uint，后项为 bstr32。唯一段根 `SHA256(ASCII DAYU_HOST_STORE_RECEIPT_SEGMENT_ROOT_V1 || NUL || u64be(8) || u64be(len(map)) || map)`。map 无 key7、自根、arrays、receipt or registry aggregate。outer key5=r8、key7 为上述段根。静态 M 既不依赖任何 archive roots，也不以 archive data 为启动凭据。

新增冻结只读值域 `HostStoreReceiptArchiveSegmentV1`（类型化结果及 exact readonly archive bytes 或其确证分片句柄）、`HostStoreReceiptArchiveCheckpointV1`（固定 SEALED 读回投影用于比较）、`HostStoreReceiptArchiveByteCountsV1`（`receipt_member_bytes,index_member_bytes,envelope_bytes,archive_bytes`），archive methods 保留现有 serializer ownership。同一 owner 的候选调用合同为 `build_segment(receipts: tuple[HostStoreOperationReceiptV1, ...], *, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = ()) -> HostStoreReceiptArchiveSegmentV1` 与 `verify_segment(raw: bytes, *, checkpoint: HostStoreReceiptArchiveCheckpointV1, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = ()) -> HostStoreReceiptArchiveSegmentV1`。两者都推导同一 typed metadata 与计数，前者从 typed receipts 规范渲染，后者必须对 exact SEALED checkpoint 逐项复核，公开 verify 不接受缺 checkpoint。segment 返回类型标明是否已核物理 checkpoint，只有经 verify 的历史可出现在另一次 build/verify 的 prior；同段 BEGIN 从同一段已验原 bytes 选择。业务持久能力仍由后继 owner 取得。避免直接让业务路径传未验 rows、排序 key、预制 index bytes、自由选择 root domains 或未经 lineage 核对的 BEGIN。checkpoint 如逐列由上游携带，按原 DDL 检验 `segment_id,first_receipt_ordinal,last_receipt_ordinal,receipt_count,canonical_receipt_byte_count,canonical_archive_index_byte_count,canonical_archive_envelope_byte_count,receipt_array_root_sha256,prior_segment_sha256,archived_head_receipt_sha256,archive_content_sha256,archive_byte_count,archive_state,sealed_at_utc_us,segment_sha256` 形状。外层未存 `sealed_at_utc_us`，其真值归已持有的真实 checkpoint，codec 只验范围。codec 可从 append-only exact raw 和 receipt head 派生可比较的摘要。 [SEALED DDL](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:582>)

验证内存边界以输入为准。先验证 `type(raw) is bytes` 与 182..1GiB 的语法包络、固定宽度和各 array count，长度与直接剩余字节一致后才进入循环。使用一份 raw 所有者加 offsets 或 `memoryview`，对每条 wrapper 保留 ordinal/span/hash 与必要的短索引投影，单条 decode 后释放 request/result buffer。需要历史 BEGIN 或 previous head 时按其受证 span 定位并用 A0 重读该条，不在结果中另存全部请求/结果副本。index 比较在原 raw slices 中按生成成员逐项精确比对，roots 增量输入 definite header 与原切片并分别计数。verify 禁止 serialize-full-and-compare、全量解码通用 map 或构建第二份完整 archive；额外内存为有界索引、位置与单条回执。build 可按已计算 headers/roots 组装一次最终 bytes，或以可重放、有序只读片段输出同一 canonical byte stream，单条编码受 A0 既有上限。

## 计量、边界与阶段缺口

- 记录 exact n8=n9、n10、n11 及实际成员字节计数。在可落盘形状中 `0≤n11≤n10≤n8≤65536`，因为有 STATUS 必有其 CLEAR_STAGE。同一完整 wrapper/member 只计一次自身字节。四个数组 headers、12 个 outer keys 与固定值的成本归 envelope。固定开销 `178`，`outer(n,oi,ti)=178+2*head(n)+head(oi)+head(ti)`，head widths 1/2/3/5 对应 0..23/24..255/256..65535/65536，真实 envelope 在182..198。逐项重测 `archive_byte_count = wrapper sum + member sum + envelope`，验证等于实际 canonical bytes 长度，最大 1073741824。索引计数保存完整实测值，早期 diagnostic 233、范围估计和 146 固定下界都不参与容量。用 incremental hash 对 header 与成员 spans 计根，避免为每一域复制整段数次。读取时容量与各 count 一开始可执行，分段逐条 bounded 解析。
- OPEN prefix 输入 `s=(count,R,I,oi,ti)`。序列 `c_j` 必从真实 codec 渲染候选 wrapper 和该候选所有 index bytes，给出 `r_j,i_j,oi_j,ti_j`。每个待评 k 使用后继 INTERNAL owner 为准确 `count+k+1` 生成并严校 `INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1` 的同类证据；检查 segment/global ordinal、INTERNAL class/result、prior hash 和实际非空长度。PREPARE 无 readback/status 由 codec 实测得0。max-fit 的范围为 `0≤k≤65535-count`，普通 admission 要求存在 k≥1，单条用 exact k=1。每 k 公式 `R+Σr_j+r_prepare(k)+I+Σi_j+i_prepare(k)+outer(count+k+1,oi+Σoi_j+oi_prepare(k),ti+Σti_j+ti_prepare(k))`。单次扫描累积 Σ，评估各实际 PREPARE 顺序表，取最大满足值。未证明所有 PREPARE bytes 单调前不做二分或提前截断。需要时返回“0 记录可受理且能保留 PREPARE”与“连 PREPARE 也装不下”两个不同状态。实现只负责字节度量、公式和候选结构，生产 capability/clock/registry 与 PREPARE bytes 真源归未来唯一 INTERNAL handler。此阶段允许标记为诊断的合成实际 A0 编码，运行时不导入 fixture。 [原计数与保留](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1469>)
- `count=0` 用于独立四个空根、array header 和容量初态。设计要求空数组的段根 framing 向量同时规定 SEALED 段物理 count≥1。单独标记空结构诊断，选用 `segment_id=1,first=0,last=0,count=0,prior=zero32`，只计算结构 preimage，公开段读写继续拒绝。最大 n=65536 的数组宽度用完整独立测量及紧凑生成输入覆盖，无需提交近 1 GiB fixture bytes。
- 本切片按独立向量冻结 `archive_content_sha256=SHA256(canonical_outer_bytes)`，真实 checkpoint owner 另核实际 locator/byte_count 和标记。段根使用唯一前像，`sealed_at_utc_us` 不进入 outer。writer singleton `receipt_archive_root_sha256` 的恢复定位归后继 owner；本切片只消费已经核过的 preceding checkpoint/segment root。

## 链、跨段 BEGIN 和读回

1. 段内按全局 ordinal 与 segment_receipt_ordinal 已知顺序消费，`segment_id` 等于 outer，局部 1..n，全局 first..last 连续，无重复、gap、混段或倒退。原 A0 每行保证 `pre_epoch+1=post_epoch=receipt_ordinal`，再核第一条的 pre_epoch 与已知前档及每条 Body key102 等于原前序 receipt 摘要。genesis 仅 segment1、ordinal1、zero prior segment/root/receipt hash，prior boot 为原 seed zero16。传 `prior` 时按 segment1 至立即前段的完整连续已核 SEALED 序列消费；每段重核 metadata anchors、前 root、相邻 ordinal/head，且传给当前段的最后一项为其立即前段。以真实前一 sealed checkpoint 和实际 verified last wrapper 链接 `segment_id,prior_segment_root,first_ordinal,prior_receipt_sha`。真正的上一条 key100 必须等于当前 key99，无跨 boot 的时钟比较推断。各操作的 pre/post business roots 仍需其 typed handler 证明，不能假设不同 read/write set 的根天然相等。
2. 同段 BEGIN 从已经在本段 verified 前缀看到的原 `SESSION_CLEAR_INTENT_BEGIN_V1` 读取。身份包括 token_id、token_hash、session_id、incarnation、generation、request_id，A0 比较 complete tuple；BEGIN global ordinal 小于 status。外段使用在已验证的真实 sealed/live chain 中精确定位的 BEGIN wrapper 和 member proof，验证原段 checkpoint/chain 以及该 wrapper 的唯一 membership。Body token 值或输入 key11 的 BEGIN locator 可以提供候选索引，最终比较取自真实链中同一已验证 wrapper。校验 BEGIN ordinal、digest、token tuple、归属和顺序，拒绝缺失、多份、未来、同 key 另一 hash、另 generation 或未被 expected prior chain 覆盖的伪段。BEGIN 跨段后保持原 bytes 和段根，续接段保存 keys8/9. 原 BEGIN 前缀无需改写。
3. `HostStoreReceiptArchiveSerializerV1.index_members(..., begin=...)` 当前保证 shape、token tuple 和更老 ordinal，A1.4 增加链 proven source selection。可用 typed verified prior segments/order-bound archive proof 的内存 lookup，避免自由 callback 或 untyped 目录读取。若没有完整 membership，任意 `HostStoreOperationReceiptV1` 即便自身摘要有效仍不能充当跨段 witness。后继 SQLite/文件 owner 在稳定 receipt rotation snapshot 执行真实 checkpoint 和 path/owner readback，序列化器只消费其精确输入状态。若恢复时收到尚未 sealed 同名 archive、同包含者出现在两条 proved chain 或缺 checkpoint，交由 run gate 拒绝，不能用当前 session 代替。
4. 读回先验证 raw canonical wrapper/index 查找至少唯一匹配，再核验完整 A0 canonical request/result/receipt identity 和 expected sealed truth。原 L1211 external-state 回放键要求 authority_sha，而 key10 字面 member 键6 是 `tracked_complete_pair_root`，所以索引可筛选，但 authority 必须通过其精确 receipt 内的原 immutable Body 字段重新比较。RUN_CANCEL 依 typed (run, request) 与必要时 first-request/version 分支回读，STATUS 由 exact BEGIN + status ordinal/hash/retention 校验。没有真实操作 codec owner 时结构层保留 raw request/result，不能根据相似字符串重新授权、重做 OLD result 或采样当前时间覆盖。
5. 固定错误归属：Body/wrapper 非规范沿用 `HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID`，重复、缺项、错分支、sort 或 index 字节不符用 `HOST_STORE_ARCHIVE_INDEX_ENCODING_INVALID`，array/header/domain/root/outer 矛盾用 `HOST_STORE_RECEIPT_ARCHIVE_ARRAY_ROOT_INVALID`，粒度、总量或 checkpoint 某计数不符用 `HOST_STORE_RECEIPT_ARCHIVE_INDEX_CAPACITY_INVALID`，段号/prev/head/ordinal 断链用 `HOST_STORE_RECEIPT_SEGMENT_CHAIN_INVALID`，原 BEGIN lineage 缺失或错绑使用 `HOST_CLEAR_RECOVERY_TOKEN_ARCHIVE_LINEAGE_INVALID`，其它完整 receipt bytes 缺失用 `HOST_STORE_OPERATION_RECEIPT_BYTES_INCOMPLETE`。固定错误不带 payload、token、归档路径或语义键字节。

## 实施选择与留给后继的合同

- 将 “complete encoded member key” 明确为每个完整 canonical member map 的 raw bytes。keys9/10/11 各自套 unsigned lexicographic comparator，长度只在一方为另一方的前缀时自然决胜，绝不另用 length-first。严格拒绝相同 bytes 或生成、读回应有的语义身份冲突。按每家已经定义的查找键验证 UQ：键9 operation/version/semantic/request，并独立拒绝同 operation/version/semantic 下两套不同 request hash；CLEAR stage 用 session/incarnation/generation/stage/stage_version；EXTERNAL stage 去 wrapper 取原 authority 字段绑定实际 scope、身份与 stage version；RUN_CANCEL 按 run/request，first-request+row version 如有再独立对照；STATUS 同一 BEGIN 身份加 status ordinal/hash 和对真 BEGIN 成员的唯一验证。排序 key 与业务查找 key 无需相同。独立混合向量完整区分 lex 与长度/receipt 顺序。
- `prior` 中的已核 segment 是纯 verifier 的完整输入之一，保持原 raw bytes 或其 exact immutable 只读 proof，出自 `verify_segment(raw, checkpoint=..., prior=...)`。外部历史 locator、活跃 writer/rotation snapshot 和 checkpoint authority 将由后继 owner 拿到。当前空链仅许可 genesis。历史顺序和实际 BEGIN membership 已可以用多段纯 codec 测试完全验证。
- 容量实现新增 `project_capacity(state, candidates, prepare_after_prefix)`。typed OPEN state 包含 active segment、first/global current head、count/R/I/oi/ti，初态支持 count0 和0汇总。候选 tuple 输入已准 A0 回执与确切 BEGIN 所需的验证句柄，未来生产 owner 提供按 k 对齐的 A0 PREPARE typed receipt tuple，从 k0 起，一一包含每个待评合法前缀，codec 依原实现重测。无生造尺寸，验全局及局部下一 ordinal 和 prior proof。结果分出零可受理而 PREPARE 可装入、实际 k≥1 以及本身无可收尾。此阶段的实际候选字节来自独立合成 A0 golden，完整 44 项 request/result maxima 与真正 INTERNAL authority 可后继验收。
- JSON companion 为 version3，下含排序稳定的 cases。每 case 明确 id、scope、exact raw archive（或 null 的结构诊断）、四组计数和根、段 preimage（或 null）、segment hash/content hash 和四项实际 byte counts。CBOR companion 镜像固定 integer-key 容器 `{0:3,1:[{0:id,1:scope,2:outer_bytes_or_null,3:[n8,n9,n10,n11],4:[r8,r9,r10,r11],5:segment_preimage_or_null,6:segment_hash_or_null,7:content_hash_or_null,8:[R,I,E,A]}]}`，固定 SHA 由独立生成器核验。它是 fixture transport，actual segment 仍用上文原 map。试验性的最大 array 计算用独立可复现生成描述加量度断言，不提交超大 raw。
- 本单元交付完整 build、verify、typed counters 和容量数学，不发出 `ReceiptFixtureRegistryV1(M)`，不消费真实文件或运行动作。per-operation 最大规格、挂起 archive durability、live/SEALED snapshot 选取、恢复 provenance、真实 ADMIN/INTERNAL 第一切换留待对应阶段。

## 可并行测试与独立验收

1. 立即可实施的窄范围为 exact headers、四根、段根 framing、A0 wrapper reader 复用和入参 typed 长度。先对独立 928/1598 bytes 与全部 empty roots 核对，覆盖四域互换、u64 字节长度错、header 非最短、key7 feedback、wrong fixed widths、尾随字节、mixed wrapper/map。同一切片按上文 sort 与 lineage 规则接完整 serializer，独立验收完成才提供公开段接口。
2. 独立生成 `archive_arrays_and_roots_v3` JSON/CBOR，覆盖普通/ADMIN/rotation、CLEAR/EXTERNAL/RUN_CANCEL、取 BEGIN/FAIL/REPAIR/COMPLETE 的真实 A0 shapes，至少一条同段 BEGIN 与一条早段 BEGIN 后跨 segment continuation，按原 wrapper 邻接重新计算 exact Body digest、prior hash/position，来回两段 bytes 一致。验证原段不被修改。增加任一索引家族的重复与 reorder、missing/wrong native witness、多个状态重复但合法 ordinal 差、unused BEGIN、错 retention/mismatch 和未找到/错误前档。两个 initial vector 复制为确定不变的数据点。fixture framing 自身需固定 field keys 和 companion SHA，不能让生产 serializer 产两边“黄金”。推荐 JSON 向量标明 `id/scope/expected four counts/array roots/header widths/exact outer bytes或其独立生成描述/segment preimage/root/content hash`，CBOR companion 只承载同一关闭投影，fixture 不是运行时 archive；文件大时把高位计数用确定来源的独立生成描述与 byte equation 替代静态超大文件。
3. 用定义好的数量 0/1/2/3/23/24/255/256/65535/65536 做四域可重复根计算与所有头变化，测试 outer181/182/198/199，A0 wrapper565/602、ordinary617、ADMIN635、INTERNAL659、index129/146 和 FAIL1098/1097/1099，容量 `cap−1/cap/cap+1`、k=0/1、65535 保留 PREPARE 到 65536、下一段 first local=1。检查 raw 元素及计数不产生 1GiB+ 分配。从同一 bytes 独立编码器对比 restart/canonical rescan，重算每段 archive_content_sha、pre/post 和 counters。无 SQL、锁、文件或网络 authority。
4. 独立计划审查复核上述明确实施选择和具体写集。冻结实现及两份 golden 的 SHA 后，运行 A0+archive tests，Ruff、Pyright、分支覆盖率，以及独立 code review H/M/L 0/0/0。后继实际 sealed SQLite checkpoint、archive file durability、rotation/ACK 的原生演练单独进行。这里的“复现”限于纯档案 bytes/链证据复核，不声明正式激活、真实资格或更多路径完成。
