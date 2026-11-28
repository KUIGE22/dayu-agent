# HostStore V3 A2.2 普通 RUN mutation R3

## 当前基线与首段决定

隔离主工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119`，clean HEAD `deac261a639b99472a4dcda42b87c771edd572de`，tree `48394dfc8cf10bdd2b8def80b555645194f20616`。R1 `ad1167cd74cca2712953e0d68b911373bf01b2879938a396ace7b255006dbbd9`、R2 `1a833e71544b914a457cc6af26601116f60b236f7cc491274a074fdd7fea2430` 和原生回执证据保留。R3 替换 R2 的可写 SQLite 首段。实际中心 owner 尚缺，调用者可自行设 `BEGIN IMMEDIATE`、`query_only=0`、然后直接提交；这些现象不能绑定唯一持久回执或 generation fence。因此 **A2.2a 仅实现正式取消纯合同：严格请求、原前驱判定、完整前后像与候选写计划、原回执语义匹配**。首次落库/提交以及同 key 的历史信任交给将来实际唯一 writer。当前不产生正式 operation response、registry 完成标记、数据库连接或 SQL。R2 独审 SHA-256 `3d9e998e6ffb4a8c1f1c1097e9146133173e786f808c637b7d88b96c4532fb30` 的 M1 由 pure scope 处理，L1 由等版本 full row 处理，M2 独立 durability/transport 仍是发布门。 [R2 独审](a22-run-mutations-proposal-review-r2-20261120.md) [R1](plan-20261120-host-v3-run-mutations.md) [R2](plan-20261120-host-v3-run-mutations-r2.md) [原唯一 owner](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1188>) [原仅首办提交](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1217>) [原取消流程](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1238>)

| 基线文件或证据 | SHA-256 |
| --- | --- |
| 原设计、已接受 A2.0、A2.1 R2 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` / `7a8f072aa4e386c821f5845c84afcd2d9d8438f0e7a741af4059537045e7fc78` / `41c5caff68d112b54e7009fb4b2484d0108d3b17e27508ee78f694647349f821` |
| `dayu/host/host_store_v3_operation_contracts.py` | `45c98ef0a95a560464f872223f4ac8f26395e1383f82a06a630f3b15db454375` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `a7f8f1101f1db64fb16a94049cdcd015007e62c74ad90f523b53b01cdc270edd` |
| `dayu/host/host_store_schema.py` | `1717b01c0043b1169fb747bf737572fcc4b0097c482d53d5b41acb3582935055` |
| `dayu/packaging/host_store_v3/receipt_archive.py` | `43cddee6ea2f3b181d86221362bcdc7cdaf7275557f436d65291996d389e949e` |
| `dayu/host/run_registry.py` | `1b6e7de83151ed77cf5988ef0d4904dc45cb324f6cce3f7115c26371643d9f9e` |
| `dayu/contracts/run.py` | `4bbae22fda99bbabacdfc272a6179117abd6be9af1737a3a871b7e1651279aae` |
| `tests/application/test_host_store_v3_run_observation.py` | `170b7c2402cd44cd942ae76d46840004020d91ea42350e5a12b157b68ead1632` |
| private transport R2 | `418ec8ee9ee77dbfb4b4a03c8d795526981509d2502c6781803ba8618d372927` |
| A2.1 原独立 vectors；A2.2 c07 真限制 | `f7496ce1c134fc87f1061bec7f161bab6d470e0a8637b7dadc9b540e7e54d774` / `da3d5b0b17e4e45bb7732c5b6604a55f49035a59c78ff2ae48f8df27c32e661a` |

## 精确纯合同

**请求。** `HostStoreRunCancelRequestV1` 是 frozen、slots、仅五字段 `(run_id, expected_state, expected_row_version, request_id, first_cancel_reason)`。client map `{0:1,1:run_id,2:expected_state,3:expected_row_version,4:request_id,5:first_cancel_reason}`。exact bytes、RFC8949 deterministic CBOR、完整消费。ID 原 UTF8 1..256、request ID 原 UTF8 1..128，均无 NUL、保留原拼写和 whitespace；state 等于原七态 tstr（不含 outcome_pending_commit）、version 为 exact int0..2^63−1；reason `user_cancelled|timeout`。总包≤2048。用原 Run codec 的 literal text/integer helpers，拒 overlong、重复/乱序/未知 key、trailing、bool、未知 enum 或 scalar subclass。当前只定义 client codec 与供内部 bytes 的附录。未来唯一 owner 从已认证、仍有效并经 registry 的 peer/binding 取静态 build，不接收客户 hash、凭证、时钟或 purpose/capability。本阶段唯一 sessionless 内部字节 map 在上述+ `6:"HOST_RUNTIME",7:build_sha256 bstr32,8:"RUN_CANCEL",9:"RUN_CANCEL_REQUEST"`。纯 codec 建造/校验此 exact typed 字节并以裸 SHA-256 得 request hash，测试 build 仅为材料。它不铸造 proof、信任对象、授权结果或 handle，也不声称已冻结未来完整普通 peer handshake。semantic SHA-256 preimage 固定 `ASCII("DAYU_HOST_STORE_RUN_CANCEL_SEMANTIC_KEY_V1") || NUL || u64be(len(B)) || B`，`B={0:1,1:"RUN_CANCEL_REQUEST_V1",2:run_id,3:request_id}`。任何调整内部身份 owner bind 时必须更新已固定黄金并重新审查，不在历史静默 fallback。

**作用域与判定。** 私有 pure function 只收上述 typed request、可空的原 `RunRecordV1` 和与记录配对的原 visibility。沿用 A2.1 `HostStoreRunVisibilityV1`，可在 contracts 单点定义并由现有 reader 导入，公开 RunRecord 契约仍严格 19 键。缺 row、PREPARATION、OUTCOME_VISIBLE 与非空 session 都是同一私有 `UNAVAILABLE`，没有存在位、state 或 canonical result，不向私有分类外漏 protected 行。若已接收普通 sessionless 行，须匹配 exact run_id，按 A2.1 校验全部原字段，错误闭合为 `SCHEMA_DRIFT`；visibility 本身类型错误或空引用/配对不一致也只说明内部漂移。未来入口仍需在 SQL 之前检查授权，且以 `run_visibility='ORDINARY' AND session_id IS NULL` 的 fixed exact-PK query 限定原前驱。接收不同 id 或空谓词不能产生正向候选。固定优先级如下：

| 当前同 scope 原行 | 私有结果 |
| --- | --- |
| lineage V1 且 exact same first ID | `REQUIRE_ORIGINAL_RECEIPT`，保留当前 first 字段/版本及原请求的 canonical identity。此分支优先于 terminal。不得从行推断已成功；same id 不同 request bytes 保持冲突。 |
| 其余 terminal 四态 | `TERMINAL_OBSERVED`，携 exact 当前原 19 键状态/版本和 A2.1 public 一行 root，业务 bool=False。LEGACY_TERMINAL 不查虚构 id；terminal V1 其它 id 不尝试原回执。 |
| active V1 且其它 id | reason 同则 `ALREADY_REQUESTED_SAME_REASON`，不同则 `RUN_CANCEL_REQUEST_CONFLICT`，闭合非提交结果、当前 status/version/root、业务 bool=False。incoming 旧 state/version 不会覆盖原首办。 |
| active NONE | 只有 exact expected state/version、可加 1 的 int64 版本可生成 `FIRST_CANDIDATE`；否则 `IDENTITY_CONFLICT`。 |

`UNAVAILABLE`、observed、requires original、candidate 用最小 frozen discriminated union，禁止依靠 truthiness 建立已完成 mutation。scope deny 与所有 nonfirst 始终不需要 time，不创建 mutation result/receipt intent。当前 pure 不推断 SQLite native encoding；未来真正 owner 再在同物理库为 fresh request ID 验证 `length(CAST(... AS BLOB))` 1..128，因此仍须守住 UTF8 wire 与 SQLite UTF8/16 两个限制。无额外公开 no-row 映射。effect、orphan、Host.cancel_run、cancel_session、pending/outbox 等语义维持旧实现入口，当前没有调用切换。

**首次计划及结果。** 独立 pure 函数接受 fresh candidate、synthetic/未来 owner 给的 UTC µs exact int 1..253402300799999999，以及仅供内部 bytes 的 32 字节 build。重查 original request 与前像足以构成 fresh 分支；复用原 c07 active/NONE/V1 row constraints 和 A2.1 time rules。只替换 row keys `9:cancel_requested_at,10:cancel_requested_reason,11:first_cancel_request_id,12:cancel_request_lineage,18:row_version`，时间用整数到 UTC 的 `YYYY-MM-DDTHH:mm:ss.ffffffZ`，晚于或等于原 created，原字节不作归一化；其它 14 公开字段都保持原值、类型和值域。该 typed `FIRST_CANDIDATE` 仅包含逻辑 expected/post 和可验证 bytes；不接受 clock provider、不读当前时间、不执行 SQL，输出不含 receipt ordinal、writer epoch、M 或连接。未来 owner 另用同一事务权威 sample 核验不早于 durable last 并供 key101。

完整逻辑结果 map `{0:result_schema_version,1:"FIRST_REQUEST_APPLIED",2:true,3:pre_public_RunRecordV1,4:post_public_RunRecordV1}`。原 row 为内嵌 19-key map，不采用别名去重、稀疏投影或压缩。与 durability 同步的候选判别：**complete result canonical bytes ≤65,536 时 key0=1，>65,536 时 key0=2**，两个 discriminator 编码都占一个 byte，可先按同宽头预算精确长度、再写唯一版本，解码在解析 rows 前先检总长及 mode，拒 small/2、large/1 或其它值。operation_version 保持1，request schema/domain、result 裸 SHA-256 和 physical roots 保持。档案中的历史小结果 key0=1 原 bytes 能匹配。这个 discriminator 已与同期容量规划协调，在 joint review 通过之前仍是提议，不能认作大小扩展的持久通过。

使用原 `_encode_run_row/_read_run_row` 的 19 键和原 TEXT/REAL/metadata，exact CBOR simple true 是 key2 唯一允许值。逻辑 encode/decode 验 active、NONE→V1、exact run/state、只变五键、原 exact session 自身不得变、版号和时序。它可保真恢复相同非空 session 的合法原行；A2.2a 的 **planner** 仍只从 session NULL 产生候选，并不批准有 session 的操作。request matching 另绑定 id/reason/expected state/version。新取消时间必须是 µs 整数生成的严格六位小数 UTC Z（27 ASCII bytes）；旧 raw 其它时间原值不变。纯 parser 的 exact cap **33,688,579 bytes**。证明是 pre 16,844,190 + post 16,844,359 +30 外层，nullable session 上限256 与其余四个最大标识、双 metadata 16,777,216、双 error_summary 65,536、两条 long datetime 和最宽整数/REAL，前像已实测可达。session-NULL planner 的最大候选为 33,688,063；两上界差恰为两份 session 的 `(259−1)×2` 字节。纯组件不继承当前 A0 65536 的拒绝，不裁剪原行。raw 超 exact cap、字段超自身 cap、非最短、错误版本或 trailing 均拒。

完整私有 physical root 逐一按 A2.1 `A=CBOR([20-key-map])` 和 `SHA256(ASCII("DAYU_HOST_STORE_RUN_PHYSICAL_ROWS_V1") || NUL || u64be(1) || u64be(len(A)) || A)`，key19 原 `ORDINARY`。pre/post 均算，用原 metadata JSON bytes、UTC 字面 offset、lossless binary64，不借 RUN_READ 的公开 root 代替物理根。可在现有 `_run_map` 抽单点原字段投影再 append 原 visibility；不要产生另一个 19-key schema parser。ordinary 的与前像 matching 须比较完整编码或 typed values 的 exact byte projection，包括 REAL bits/文本原样。

**原回执匹配与依赖。** 纯逻辑 contracts 模块不依赖 packaging/A0。现有 `runtime_broker_handlers.py` 增一项不接 SQLite/Connection/clock 的私有纯 receipt 比对：输入 exact 原 wrapper bytes、原 typed request/内部 build 与 current ordinary first context，调用原 A0 strict `decode_receipt` 和本操作逻辑结果 matcher，并以原 A0 导出 expected kind3 member 作为后续 owner 比对的值。校验 Body operation id/version/class/result= `RUN_CANCEL_REQUEST_V1/1/MUTATION/APPLIED`、canonical request 完整 bytes 与裸 hash、semantic key、result bytes/hash、old pre/post physical roots、keys95..98 与 kind3 full tuple（run/id/first/post-version/ordinal/hash/result_code），key101 µs 重构 exact post cancel TEXT，原 expected state/version 等于嵌入 pre，current lineage=V1、first id/time/reason 字面值等同、当前版本≥原 post。若版本恰相等，要求当前完整 private physical row（原 19 键加 `ORDINARY`）与原 post exact canonical bytes 一致，拒同版本 owner/metadata/state/其它字段漂移；版本严格增加时，只取 exact 原 run/session/ORDINARY identity 和不可变 first tuple，绝不据后来行重造原响应。请求同 id/reason 但其他字段或 build 改变仍拒，任意 coherent rehash 的错 wrapper/master tuple 仍拒；current 合法后续状态或版本不同，依旧按原结果 bytes 核验。被要求的 input type 精确 bytes，拒把裸行或 bool 当回执。匹配只报告结构/业务相等并返回 immutable 已匹配结果材料及 expected kind3 bytes。derived kind3 和原 wrapper 来自同一来源，绝不能单独证明 index 已登记或 archive inclusion；匹配材料独立于 live/SEALED provenance，不能证明传入 wrapper 已提交、属于 active generation 或位于 SEALED。未来真 owner 在同一受控 scope 分别证实 live exact unique/index，或 A1.4 整段、checkpoint/chain/book、kind3 inclusion 与唯一原回执。仅它可以返回已耐久 FIRST/True。原 A0 物理限制仍约束可由此分支读取的旧格式。大逻辑 V2 result 可以独立正确形成和校验，当前原 A0 读镜像硬限和 c07 禁止这个持久候选，不能合成短“替身”或 silent fallback。 [原 archive shape](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1463>) [原全键](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1211>)

## 独立黄金及执行条件

字节黄金以 stdlib 最短 CBOR 与现有 A2.1 `_encode_run_row` 交叉。原 native 证据 `probe.py` SHA-256 `df706064bc104f1f477c3605af486499eed107ba5cc1ffb01be4ced5c36890e3` 在真 SQLite 3.50.4 c07 WAL/FULL/FK 中观察已写入的大合法普通 running/v7、回滚内 v8 和真实 A0/CHECK 失败。新连接十表回到原事实，纯模块不承接该外部 fixture UPDATE。65,536 结构正例和 65,537 双重负例没有形成任何耐久首办。独立重跑 JSON 相同。 [原生结果](a22-result-cap-proof.X8Fk5U/result.json) [controller 独立重跑](a22-result-cap-controller.MTPnhp/terminal.log)

固定向量：run_id `run_size_probe`、session null、service `prompt`、scene null、running/v7、created/start 都为 `2026-01-02T03:04:05.100+08:00`、owner pid42、owner start IEEE754 `0000000000000001`（最小正 subnormal）、boot null、completed/error/cancel columns 初为 null、lineage NONE。metadata 原字符串 `{ "chat_key" : "` + 重复 ASCII m + `", "filtered": false }`，保持首尾原字节，总宽指定。申请 `a22-synthetic-cancel/user_cancelled`，首次 UTC `2026-01-01T19:04:06.100000Z`，结果 running/v8。build bytes0..31 固定。

| 独立向量 | bytes | SHA-256 |
| --- | ---: | --- |
| client request | 68 | `cd14a60bb78b685efc490a9463c6cbdeaa47700e719cc482f0abd39d90d9303c` |
| 内部 request | 149 | `22fd7b944b7f16085e2fd326e05ed6cd2970693a17e2fdf708efa3bc84d1d469` |
| semantic 全 preimage | 115 | `71e3217dbd46dbb7d2940b8f407fb1b3b9ab614b517aa7f155b373c93af96ebd` |
| native 70,000 metadata 原 19 键 | 70,143 | `0cbd81a7237cb1050621108048409b16dd417658e2de8bae3998e45c27b769ba` |
| 同 native 后像 19 键 | 70,203 | `de9acac4be6d65fd9989ca335bcab8ea7761cf1c3c4be74c3a763743907e0591` |
| 同 native pre/post 组装的提案 V2 result | 140,376 | `e7892ba732f254fa0892becd87ae98bd58b85ecb2e1c3b6fd7aaf6c1674e18b1` |
| 单个最大 metadata 16,777,216 的纯 pre-row | 16,777,359 | `32da98e97921cbdcd6467fb9bc8b13c82f2a8079db98c5db5d6800842ae00505` |
| 同纯 post-row | 16,777,419 | `d0b26757d1fe6cfc3bcabbb2ad9383d3e34a68e97361f73ff3a891a4371c7deb` |
| 双行最大 metadata 逻辑 result V2 | 33,554,808 | `aa01970a371e81932d8717b71307d990de72e8e18b230068974757e53ed451e4` |
| 双行全部最大字段，session NULL 的 result V2 | 33,688,063 | `a2f38ef28e43e7192f371d569a9fe2339f1ad847080ad3678fa5a1bae6dea1b6` |
| 双行全部最大字段，相同非空 session 的 result V2 | 33,688,579 | `61657c86f1f42ace8944ed6c16bfdee748aec0817cea41070cdbcc270a4645b5` |
| 最大 metadata pre/post physical root | 32×2 | `b58b8f677adce47835b32fcc6c4c9289e662a7536b9d2c11be38878fd3aa50a0` / `0eebe5876953cb3920fec77bf78f7559b9ee89b554dfd668e7fb760d7f908216` |

全部最大字段的同组衍生：run/service/scene/boot 分别 `r/p/s/b`×256，偶合非空 session 则两行 `z`×256；created/started 改为 `2026-01-02T03:04:05.100000+08:00`，error_summary 为 `e`×65536，owner PID=2^63−1，pre/post version 分别 (2^63−2)/(2^63−1)，首次 id 为 `i`×128。其它字段同组保留。用独立 stdlib helper 重建每行和完整结果；二十多 MB 不入库或 Git。≥65,537 的新黄金改变的唯一 header 字节是 key0=2，原 native `proposed-result.cbor` 的 key0=1 只保留为 R2 旧约束探针；底层精确 pre/post 没有变化。最大向量是纯 codec，不构成 SQLite 或回执已持久见证。

只允许修改 `dayu/host/host_store_v3_operation_contracts.py`、`dayu/packaging/host_store_v3/runtime_broker_handlers.py`（只新增纯匹配或挪用原 visibility 类型）、新 `tests/application/test_host_store_v3_run_cancel_body.py`、`dayu/host/README.md` 与 `tests/README.md`。existing pure type/function 排布和 Chinese Args/Returns/Raises 随原项目要求。read helpers、SQLite/schema DDL、archive serializer、registry ids/missing、runtime main、transport、legacy Host/API、PG、provider 和安装发布配置维持。本轮无库写入口或真实运行对象，证据全部 synthetic，后续收敛使用 accepted owner。

1. 覆盖 request exact 68 bytes、strict contextual bytes、两 hash、语义键不受 expected/reason/build 影响但 canonical hash 必须受影响。exact keys/types/length、Unicode UTF8 128边、无 NUL、整数 overflow、会形成错误 literal 的 `true/1` 混淆、过长、trailing。不得改其它 RUN/五读 contracts 的 wire 行为。
2. 覆盖 fresh 三活跃态、原终态四值及原 LEGACY_TERMINAL；active V1 same/other id、同/异 reason；terminal V1 same/other id、迟到请求和 stale expected；private scope（PREPARATION、已发布 OUTCOME、session-bound、missing）统一，无 payload。验证 version int64 overflow、UTC 最大值与 offset chronology，candidate 无 authority、全部分支不触发 SQLite、wall-clock 或 commit。对完整 stdout/str 抛错不显示原 row/metadata。
3. 使用真实原 A0 body 的纯 synthetic fixtures 中正确日期和 clocks，测试 bare exact request/result/hash、physical roots、key95..101 与 kind3；clock/key/peer/前后版本/遗留 lineage/归档 index 等任一位置动过，即使合法重新计算 digest 也应按真实业务拒。覆盖同 id 改 bytes、same-version 字节相等与 owner/metadata 未增版本漂移、后续版本 terminal replay 仍匹配原结果、形状正确但不同 key、错误 operation class 或不应提交的 receipt。当前只测 expected kind3 的 exact 字节，不把 A0 wrapper 声称为 active/SEALED membership。大向量见上表；精确测 65,536/65,537 mode 交界以及 short/2、long/1、33,688,580 raw 超界和多/缺一个字节。SQLite native 能力只由此前固定 proof 作证，当前纯测试不得制造一个“成功提交”。
4. 在同源基线跑受影响模块及原 V2/A2.0/A2.1/receipt/A1.4/P0-private-transport 回归，并运行同原 exact wheel 五段证据、Ruff/Pyright、两文件 affected 源分支≥80%、独立 H/M/L 0/0/0。wheel 文件集合、公开 broker 和拒绝规则保持。

## 接入与发布前尚需闭合

A2.2b 不复用 R2 raw sqlite 写入口。先批准实际持有同 generation fence、精确 receipt/slot/archive preconditions、peer、M、完整 registry 和 A1.4 capacities 的统一 transaction owner；唯一 owner 在真实可写 SQLite tx 读前像、将计划落为 fixed exact row CAS（仅五列）、重新读实际原 20 列，原子保存完整业务结果/原 receipt/epoch+1/chain head。必须先完成针对大合法 row 的专门 durability/transport 计划和 accepted limits；现有 c07 key15 64 KiB、wrapper 128 KiB 与 A1.4 segment cap 各自独立。只对 exact APPLIED tuple 扩展的 c07 key15/count CHECK、A0 Body/wrapper/raw/嵌套 archive decoder（先按 operation 判 bstr cap）、exact max/member/index hash、OPEN count 与 PREPARE actual-fit、SEALED 混合成员和独立 rollback/ACK，均由专门计划闭合。普通 authenticated transport 同时覆盖 FIRST 双行及其它结果的完整单行；CUTOVER 专有 64 KiB lane 保持。合法历史不接受截断、丢字节或永久拒绝。OLD staging 重建、精确成对 authority、one actual commit-ACK loss+new backend exact read、commit 前断连、真实并发争抢、活/SEALED 历史同键回执皆由该 owner 去证明。当前没有迁移、权限或新规范 bstr 方案授权。A2.2c 沿 R2 的真实旧 caller map 完成 ordinary create/ensure、转态、orphan/shutdown、pending/outbox、session barrier 和 clear 成员 lease/fence；OUTCOME_VISIBLE 与 PREPARATION 沿已接受 A2.0 专有路径。A2.3 继续实际 PG authority→本地 NO_IO→单次 PG consume→SQLite promotion/publish，全部合成无真实 provider。 [完整 A2 顺序](plan-20261119-host-v3-run-visibility.md:76)
