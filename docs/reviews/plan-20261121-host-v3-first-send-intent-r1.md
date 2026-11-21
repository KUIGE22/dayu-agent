# Host Store V3 首次 SEND_INTENT

基线 4cb139896731eda24368d6e82830c105f72accbd，tree 03e4dacdee92cb40368626b302975439daf45619。依据原设计第448、1188、1211、1499–1500行，及已验收 NO_IO 内核、投影和 OPEN 重放。原设计保留 OUTCOME_PROVIDER_RECEIPT_APPEND_V1 和跨库提交顺序，未规定该首次操作的 Host 请求字节。以下冻结此操作 v1 的 phase0。业务写入只针对隔离合成场景。

修改范围为 dayu/host/host_store_v3_operation_contracts.py、dayu/packaging/host_store_v3/runtime_broker_handlers.py、tests/application/test_host_store_v3_first_send_intent_owner.py、tests/application/test_host_store_v3_first_send_intent_projection.py。独立短黄金可内嵌。已有 NO_IO 语义、A0、schema、注册、公开入口和其他已验收源码均沿用。

## 字节合同

- 私有类型请求的确定性 RFC 8949 CBOR 外层为 `{0:1,1:0,2:first}`。phase0 表示 FIRST_SEND_INTENT，本切片拒绝其他 phase。内层 `first={0:1,1:authority_13_map,2:0,3:provider_request_fingerprint_bstr32,4:route_bstr32_or_null,5:model_bstr32_or_null,6:account_bstr32_or_null,7:no_io_receipt_ordinal,8:no_io_receipt_sha_bstr32}`。4–6逐个可空，来自原 owner 冻结的 provider 请求事实。ordinal 为正 i64。严格复用原13项编码与边界，包括 issuance、expiry、dispatch0 和 Host run id。拒绝非最短、越界、重复、缺失、额外或错型。key3 是 provider client 请求指纹，独立于 PG 发行请求指纹。A0 key7 只保留该逻辑申请的完整 outer bytes。生成时钟、叶字节和 hash 留在结果与后根。
- 令每个域均为 ASCII 后接 NUL，长度均为字节。A0 key6 为 `SHA256(DAYU_HOST_SEND_INTENT_REQUEST_V1\0 || u64be(len(request)) || request)`，key8 为 `SHA256(DAYU_HOST_SEND_INTENT_KEY_V1\0 || u32be(len(run_utf8)) || run_utf8 || u64be(0) || u64be(0))`。semantic 不随请求指纹改变。
- 复用 agent_execution.py 的原 UsageObservationV1、RunProviderReceiptV1、ReceiptEntryV1 和各自原 encode/parse/hash。生成 NOT_OBSERVED usage，八个计数均为 null。叶为 run、request0、SEND_INTENT、原可空 route/model/account、NULL provider id、原 usage bytes/hash、真实 owner UTC；用原 canonical JSON bytes 和原域哈希，限 1–8192 bytes。ReceiptEntry 为 lifecycle0、request key3 指纹、NOT_OBSERVED、原 provider_operation_identity_sha256_v1(NOT_OBSERVED,None)、typed leaf 和原 leaf digest。A0 key15 直接取原 encode_receipt_entry_v1 的 canonical JSON，key13=APPLIED。key14 为 `SHA256(DAYU_HOST_STORE_CANONICAL_RESULT_V1\0 || u32be(len(op_ascii)) || op_ascii || u32be(1) || u32be(len(result)) || result)`，op 为 OUTCOME_PROVIDER_RECEIPT_APPEND_V1。ProviderObservationAppendPayloadV1 需要既有 SEND_INTENT，沿用为独立的后续观察语义，本切片不复用为首叶。
- 前后业务根用 `SHA256(DAYU_HOST_SEND_INTENT_BUSINESS_ROOT_V1\0 || u64be(count) || u64be(len(cbor)) || cbor)`。前像按顺序为两个 CBOR 成员 `[1,[run_id],runs20]`、`[2,[run_id],escrow24]`，后像保留相同 run、替换 escrow 后像，再追加 `[3,[run_id,0,0],provider_receipt21]`。所有 row array 是原 SQLite 全列固定顺序与现 NO_IO 原型。runs owner REAL 按原 finite binary64 big-endian bstr8，其他标量保留原 INTEGER/TEXT/BLOB/NULL。runs 创建时间 TEXT 按实际 SQLite 原字节。A0 仍唯一原 0..102 Body/wrapper、16原 M、普通回执保留 defining tuple/bitmap 和其他闭合空字段。封 A0 后 writer 摘要 `SHA256(DAYU_HOST_SEND_INTENT_TRANSACTION_V1\0 || u64be(len(T)) || T)`，T 为 CBOR `{0:1,1:a0_digest_bstr32,2:owner_monotonic_us}`。沿原 writer 相邻规则和实测归档计数。

## 私有执行及独立恢复

1. 在原 owner 持同 scope/generation 围栏和 BEGIN IMMEDIATE 的真实 WAL/FULL/FK 主库写连接上，私有 `_execute_host_store_first_send_intent_v1` 先查精确重放，再判首次。writer 必须原 owner 在实际私有持有范围内开启。复用 owner 的 `_Binding.verify` 和围栏 recheck，按当前 scope 核主文件、路径/父 FD、dev/inode/uid/gid/mode 及 WAL/SHM 原事实。由原 owner 在同一 held-file 下新开 SQLite mode=ro、query_only、真实读事务，连接须独立于 writer。两连接的实际 main canonicalfilename 必须对应已挂接的同一持有主文件。读前和读后重查实际 FD、nofollow path 和 generation。没有新路径、回调、授权或只含 receipt SHA 的证据入口。
2. 首次通过该独立快照调用原 `_read_host_store_runtime_slot_reserve_v1`，用同 authority 和实际 run service/scene 锚定原 NO_IO 请求、A0 ordinal/hash、原 M、writer 和已核 OPEN 链。独立快照的实际 writer 与写根的原 writer 前像相同。写根再核原 A0、同物理 runs20/escrow24、实际 source locator 和完整13项。原 run 仍 created/v0/PREPARATION，escrow NO_IO/v0，所有 provider leaf 均不存在。fresh 的 owner 时钟满足 `issued <= owner_utc < expiry`，并复用已核 boot lineage 连续性。用现有 genesis/已核 SEALED prefix 与实际 W19 锚查 OPEN。独立快照无法看到同一写根中未提交 NO_IO，内容相同的 clone 也无法通过同文件锚。
3. 私有 `_persist_host_store_first_send_intent_v1` 在一个原 SAVEPOINT 完成四次 DML，各正好一行。先插入原21列叶，按 DDL 使用完整 12 列 escrow FK（仅省略中立13项的 issuance）。再按全24列做 escrow CAS，只将 state 置 SEND_INTENT_COMMITTED、version 置1，updated UTC 置同一次 owner UTC。保持 created UTC 与 NULL manifest/envelope/sink/recovery。随后原 A0 106列 INSERT 和 writer 全19列 CAS。原 runs20 参与前后相同校验。实际回读所有四写及 run，重算叶/Entry/A0、两根及 writer 后像。失败沿原 rollback/unusable 规则，父 owner 持有根提交。组件不入 PONR 或 provider IO。
4. 私有 `_read_host_store_first_send_intent_v1` 在独立真实只读快照并重核同 held scope，以 operation/version/semantic 找唯一实际 OPEN 回执，LIMIT 2 且无 request_hash 预筛。用同一实际 writer/已核 SEALED prefix/OPEN head-suffix 核 A0、前驱 locator 与完整原申请。核原 NO_IO A0 commitment，按其原 UTC、原 run、实际 escrow v1 还原 v0 前像，校验其原 request、原根及 SEND 前根。禁止以 v1 现态调用只支持 NO_IO/v0 的旧 replay。用实际 runs20、escrow v1、唯一原 0/0 叶21 核结果 Entry、原 bytes/hash 和后根；叶本身没有请求指纹列，指纹由 A0 请求和结果同时锚定。历史 exact replay 无 live expiry，返回原 Entry/locator，零 DML 或 epoch。半态、重复、正文冲突、错 predecessor、非 v1 或 SEALED target 拒绝。fresh 和 replay 均使用已有 SEALED keys guard；已归档目标不得被当成空前像。本组件要求原 NO_IO 和首 SEND 的证据仍可在当下 OPEN 段精确查证。通用容量/PREPARE、SEALED target 恢复与后继生命周期留在正式 owner 编排。
5. 本改动提供实际私有写路径和查证。原 owner 准入、真实 M/bitmap3、44 项操作、三次 ADMIN、安装与服务启动沿原 A2 合同。不得用测试 context、内容相等收据、static hash 或返回对象批准正式准入。无 PG、外部 provider 和授权适配。

## 原生验收

- 原 fixture 使用真实 NO_IO 写根独立 COMMIT。首 SEND 使用不同根，成功后故意丢弃回复，以新 SQLite RO 连接查证原 Entry/叶字节、指纹、四表、唯一跃迁、原 runs 和一位 epoch。重复、过期精确恢复、只读 authorizer 零 DML/epoch，及另一条真实同段回执后的重放。
- 负例覆盖同连接、未提交 NO_IO、物理 clone/替换、错误/缺失 locator、同 key 换请求指纹、authority/leaf 拼接、过期首次及 partial sources。对 leaf/escrow/A0/writer 四步用真实 SQLite authorizer 拒绝，另用实际 trigger 篡改后像，独立冷读确认完整回滚。
- 独立 golden 钉字节与所有域，覆盖 phase、leaf 8192 上界、两个 0、原 leaf/Entry JSON、空和非空 digests、20/24/21列根、事务摘要。跑本两测试、NO_IO/A0/原 provider codec 回归、Ruff/Pyright 和 git diff --check。


## R1 前驱次序和同链查证

原 NO_IO A0 的 ordinal 必须严格小于选中 SEND_INTENT A0 的 ordinal。重放须从该实际 NO_IO A0 开始，按现有 schema 和物理链规则核验当前 OPEN 段的完整连续后缀。该后缀必须经过选中的 SEND_INTENT A0 原 ordinal/hash 并到达实际 writer 链头。允许中间存在无关的合法回执。仅校验 SEND_INTENT 自身开始的后缀不足以查证原 NO_IO 前驱。原生正例包含合法交错回执，负例覆盖断链、晚于 SEND_INTENT 的 NO_IO 候选和游离前驱，均不得进入写入或返回历史成功。原 leaf 的 8192 字节为超界拒绝上限，真实首叶向量按原合同生成，无需构造恰为 8192 字节的有效首叶。其他文件范围、编码和 held-file/generation 条件沿用原计划。
