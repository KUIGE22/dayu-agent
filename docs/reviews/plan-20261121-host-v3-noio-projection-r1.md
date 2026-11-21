# Host Store V3 NO_IO 投影

基线 f1da773bdcbd5683672b5e26997c190b03336441，tree 6aa77b21ab5831cf7796e5378dfd3e293655fc6e。依据原设计 §6.4，SHA-256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81，现事务核 R2 及 plan-20261119-host-v3-receipt-codec.md 第87–89行。本文将 R2 的 A1 源码实现许可延伸到该 handler 的投影与本地重放。采用以下 NO_IO 专用公式，§6.4 第1274行的 SESSION_CLEAR 公式不成为全局规则。既有 ADMIN、RUN_CANCEL 与 A0 编码保持原合同。

修改范围包括 dayu/host/host_store_v3_operation_contracts.py、dayu/packaging/host_store_v3/runtime_broker_handlers.py、tests/application/test_host_store_v3_runtime_slot_owner.py、tests/application/test_host_store_v3_runtime_slot_projection.py。新测试可内嵌最小独立 golden，README 仅修实际过时说明。

## 固定字节

所有 map/array 都用 definite-length RFC 8949 deterministic CBOR，整数最短，固定键无缺省、额外或重复。域名为 ASCII 后接一个 NUL，长度按字节。操作 OUTCOME_RUNTIME_SLOT_RESERVE_V1，版本 1。

- 类型 HostStoreRuntimeSlotReserveRequestV1 为 frozen/slots/kw-only，只有 authority、service_type、scene_name。请求 CBOR 为 `{0:1,1:authority_13_map,2:service_type,3:scene_name}`。复用 `_authority_cbor_v1` 与原验证器的13项原类型及顺序，包括 PG issuance 和 expiry。run 匹配 `run_[0-9a-f]{32}`，dispatch=0。service 为 UTF-8 1–64 字节，scene 为 null 或 UTF-8 1–256 字节。TEXT 严格 UTF-8/NFC、无 NUL 或首尾空白。首次要求 `issued <= owner_utc < expiry`。
- A0 key6 为 `SHA256(DAYU_HOST_RUNTIME_SLOT_REQUEST_V1\0 || u64be(len(request)) || request)`，key7 为请求原字节，key8 为 `SHA256(DAYU_HOST_RUNTIME_SLOT_KEY_V1\0 || u32be(len(run_utf8)) || run_utf8 || sink_bstr32)`。run 和 sink 另按物理唯一性检查。
- 结果 CBOR 为 `{0:1,1:run_id,2:sink_bstr32,3:0,4:0,5:created_utc_us,6:"RUNTIME_SLOT_RESERVED_NO_IO"}`，键3为父版本、键4为 slot 版本。A0 key13 为 APPLIED，key15为该原结果字节，key14 为 `SHA256(DAYU_HOST_STORE_CANONICAL_RESULT_V1\0 || u32be(len(op_ascii)) || op_ascii || u32be(1) || u32be(len(result)) || result)`。回执身份不进入结果。
- A0 keys11/12 各为 `SHA256(DAYU_HOST_RUNTIME_SLOT_BUSINESS_ROOT_V1\0 || u64be(member_count) || u64be(len(raw)) || raw)`。前像 raw 为 `0x80`、count0。后像 raw 为按顺序两个成员 `[table_code,[run_id],row_array]` 的数组、count2。table1 为现行 `_NO_IO_RUN_COLUMNS` 20 列，table2 为 `_NO_IO_ESCROW_COLUMNS` 24 列。INTEGER/TEXT/BLOB/NULL保留原标量，runs 索引15的有限正 REAL 打包成 big-endian binary64 bstr8，其余列拒绝 REAL，所有列拒绝 bool。runs 索引5的物理 TEXT 来自 `(UTC_EPOCH + timedelta(microseconds=owner_utc)).isoformat()`，整秒省略小数，有余微秒时恰六位，结尾 `+00:00`。哈希以实际原文本为准。escrow 索引22、23 与结果 key5 为同一整数 UTC 微秒。
- 原 A0 seal 保留唯一 103 键 Body 和 wrapper。keys0..2为新 ordinal、原 active segment、新段内序位，3..5为操作、1、MUTATION，6..8按上文，9..10为前后 epoch，11..15按上文，16原 M，17..98为 null，99..102为 prior boot、owner sample boot、owner sample UTC、原链头。新 ordinal=post epoch=pre+1，段计数进一。封存 A0 后 writer 摘要为 `SHA256(DAYU_HOST_RUNTIME_SLOT_TRANSACTION_V1\0 || u64be(len(T)) || T)`，`T=CBOR({0:1,1:receipt_sha_bstr32,2:owner_monotonic_us})`。链头为该 A0 digest，按实际 serializer 计量增量推进两计数，保留原 M、defining tuple、bitmap。业务根不含 writer、receipt 或派生计数。

## 同一私有 owner 路径

- `_prepare_host_store_runtime_slot_reserve_v1` 接收类型请求、可信 OwnerIdentity、同作用域实读 WriterRecordV1、HostStoreClockSampleV1 和 owner 已核持久链 boot 集。复用 `_check_host_store_writer_clock_v1`。调整 `_runtime_slot_no_io_rows_v1` 直接依赖请求、owner 和 UTC，从实际预期业务物理行生成根、原 A0 和相邻 writer。私有执行路径在原根事务读 actual writer，判定 fresh/replay/conflict，fresh 直接接 preparer 到原 `_persist_host_store_runtime_slot_reserve_v1`。根 owner 提供现行围栏与实际持久链/容量前置。沿用原 WAL/FULL/FK 与主库检查。此处只计量该候选的实际增量；通用 OPEN/SEALED 容量与 PREPARE 保留位的判定属于后续原 owner 编排，不能借首 ADMIN 或首段专用包装器替代。
- 持久化核逐项重算请求、semantic、结果、根、相邻 writer 和 last transaction digest。全19列校验实际 writer 前像并再次要求 run/sink 未占用。封存一个候选 A0，保持原106物理列、四表 SAVEPOINT、全列 CAS 和 rollback/unusable。重新读出实际20/24列及 SQLite 类型，由原物理值重算业务根与 key12 比对。删除旧 opaque fixture 形态，无生产兼容分支。执行返回原结果 Body 及 receipt ordinal/hash，根提交和对外公布由父 owner 负责。
- 本轮加入 active OPEN 段、当前 run/escrow 仍为 NO_IO/v0 的原请求重放。先按 operation/version/semantic 读取实际 receipt，LIMIT 2，禁止预筛 request_hash。唯一实际106列经原 physical serializer 验证，逐字节与输入的完整 canonical request 相等，复算 keys6/8/11/12/14/15。同一 snapshot 验证回执处在当前 OPEN 段且关联实际 writer 链头。顺序验证匹配回执至段尾的有界连续后缀，核对 segment、相邻 ordinal/epoch、前哈希、boot、UTC，尾回执无需后继。用实际物理业务行和原提交 UTC 核对13项身份及全真实根，其中发行时间来自原 request bytes。原请求过期仍返回原结果和 receipt，无 DML、无 epoch 推进或权限。无回执且无物理占位才是 fresh，重复、异字节、占位缺证、状态已推进、异常时钟或链断拒绝。SEALED 和后继状态的外层恢复另行实现。
- 不开放新入口、打开库、提交根事务、mint 权限、启动服务、修改 schema/registry 或调用 provider/PG。正式 A2 准入继续依赖 44 项真实操作、三次 ADMIN、真实 bitmap3/M、安装测量和可信 owner 入口。本轮原生写验证仅为组件资格。

## 最小验收

- 独立 golden 钉住 request、semantic、result、两根、A0 wrapper、writer 摘要。覆盖非 ASCII、null scene、整秒及余微秒、PG issuance、REAL 原位、PREPARATION、全20/24列、错域/长度；任意叶被换且重封 A0，持久化仍拒绝。
- 现 native owner 测试全部使用真实 preparer，保留测试持根 COMMIT/ROLLBACK、SQLite authorizer 拒绝、trigger 改写读回、CAS 失败和弃用断言。独立只读 reopen 核对四表。重放核对原字节、原 ordinal/hash、过期只读、同段后续有效收据、无 DML/epoch；改参、残缺配对或链断拒绝。
- 跑两处测试、原 A0/首 ADMIN/RUN_CANCEL 回归、受影响 Ruff/Pyright 和 git diff --check。


## R1 已封存 BEGIN 前驱

私有 read/execute 增加 keyword-only `prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = ()`。该参数只由原 owner 提供已验证、同作用域的不可变 SEALED 前缀证据。先用原 `_scan_from_prior` 核验从 genesis 起的完整前缀，再严格核对 `(scan.segment_id, scan.head.ordinal + 1, scan.prior_root)` 与实际 writer 19 列中的 `(active_segment_id, active_segment_first_receipt_ordinal, receipt_archive_root_sha256)`。空元组也走相同核验，只有实际 writer 仍锚 genesis active 段时才可通过。读取 OPEN 后缀中的状态 token 时，原 BEGIN 必须唯一来自实际 active 物理记录或已核 `prior.begins`，缺失及双来源均拒绝。历史 BEGIN 从已核不可变记录独立读回，作为原 `read_physical_row` 的 BEGIN 证据，执行其完整 token 和 index 核验。任何 fresh/replay 分类前检查已核 `scan.keys` 中 operation/version 1/semantic 的身份前缀，匹配 SEALED 身份即拒绝，避免已封存原记录因当前物理占位缺失而变成 fresh。该组件的重放目标仍限定 OPEN。无新 callback、文件路径参数、授权或代码文件。新增回归覆盖 token 的真实 SEALED BEGIN、前缀缺失/错锚及 SEALED 身份仍阻止 fresh。
