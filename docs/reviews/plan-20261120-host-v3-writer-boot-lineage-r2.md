# Host V3 writer 持久 boot 连续性证明 R2

## 冻结和覆盖关系

主隔离树 clean HEAD e65651bac15cdc79a164fb151a49965404b1f6dd / tree 885c1cbff59f0e707ce360c172f6b5c2f8658a22。R1 SHA‑256 6c7c0dd54874e20bc927c6727a3f49043decffa65c71d3d0e8d149aa5986f300 按原字节保留。R2 替代 R1 的历史入口返回类型、PREPARE 边界及同时进行两项验证的调用顺序。继续采用原局部 SEALED 折叠、完整原 receipt chain、L498 错误和合成验收。当前 archive source 7e1de30d22e0265abf1b164868ba37a8ae8a98eb2163ed3e99a91f89a88c8e59，DDL 78de2d9505231c1e49e0329c1c51172c9342d2b8c510538369692f221fd45be2。生产完全限 archive 层，未开 writer facade。 [原 R1 完整计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/a2-run-visibility.DLc73A/plan-20261120-host-v3-writer-boot-lineage.md>) [原时钟条款](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:498>)

## 历史上限和容量留位

严格历史只校验现存记录，内部取可信 head 的现有逻辑需区分已持久边界和新增 PREPARE 留位。历史入口允许 0≤receipt_count≤65536；first_receipt_ordinal 是原 positive int64，计算最后全局序号 first+count−1 并限制≤9223372036854775807。仍核结构/slot 型别、实际 wrapper 字节、四数组 member 形状及正数域、原头/epoch/prev hash/boot、完整 proof 流、1 GiB 的实际外层总量。允许实际已写满65536条的 ROTATING 前缀，接受最后全局序号恰到 int64 最大值的真实完整历史；两者都不提供下一条的空间。History-only 的输入仍沿用现有 HostStoreReceiptArchiveOpenStateV1 作为持久活段观察 DTO，其名字不授权旋转模式。实际已锁 writer 的 OPEN/ROTATING 与模式准入由未来 owner 另证。

严格容量入口约束完全保留：receipt_count<65536，且 first+count≤int64max，供独立 PREPARE 留位；随后继续对每个候选和精确 PREPARE 核原 epoch/局部序、R+I+outer 和 1 GiB 公式。历史和容量联合入口执行同一套容量边界。不能把满段或序号已耗尽的历史结果当作可以继续新提交。用私有参数将现有 _open_archive_head 的共同类型、范围、头和 genesis 真源分给两个入口；保留原 _SegmentScan/_advance_head 一行一行的真实链核验。 [现有头边界](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:2165>) [原 PREPARE 约束](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1475>)

历史中的强负例不得因容量失败而误判。真实连续合成65536条（最后一条为实际原形 INTERNAL PREPARE、当前 native SQLite 临时 writer 模式 ROTATING），从实际同快照逐条受证读回应通过历史方法，原/联合容量都拒绝。int64max 通过内部 history-head 边界单测与相邻真实合法 int64max 头→收据做算术验证，不造假的 genesis-to-max 档或声称实测了 2^63 条记录；同一个高序号无真实完整前缀必须公开失败。分别验证 65537、int64max+1、cap 缺 BEGIN/root/末头以及真实已写入的旧 UTC 回退等独立负项。

## 方法、返回类型和一次扫描

- HostStoreReceiptArchiveSerializerV1.verify_writer_boot_lineage(state, *, prior, open_receipts, writer_last_committed_utc_us) -> HostStoreReceiptArchiveWriterBootLineageV1。三个 keyword-only 都必填。返回 frozen slots DTO 的 exact.writer_epoch: int、receipt_chain_head_sha256: bytes（32）、boot_id: bytes（16）、last_committed_utc_us: int、chain_boot_ids: frozenset[bytes]。这些来自已核真实 head、原 key101 与局部折叠；expected writer UTC 只用于比较。真正 genesis 继续实际耗尽明确空流、空 prior、原 seed/head 和零 UTC。所有普通历史体均核全链/最终 count/hash/boot/R/I/oi/ti。只读方法不读取实际新 clock sample。
- 新联合方法 HostStoreReceiptArchiveSerializerV1.project_verified_writer_open_capacity(state, candidates, prepare_after_prefix, *, prior, open_receipts, writer_last_committed_utc_us) -> HostStoreReceiptArchiveVerifiedWriterOpenV1。其两个 exact immutable 字段 lineage: HostStoreReceiptArchiveWriterBootLineageV1，capacity: HostStoreReceiptArchiveVerifiedCapacityProjectionV1。先核必须留位的既有严格 state/arguments，再以一次真实 _projection_scan 完成同快照完整 OPEN 链及时间折叠；冻结只描述已提交事实的 lineage 之后，在同一私有扫描器的已核前缀上执行原候选/PREPARE 算法。可从原 _project_archive_capacity 抽出只消费已经完成的私有 scan 的度量段，联合入口不再从另一个游标、Iterable 或现有公开入口重新读取。未来受信 writer 可先将单次 native sample 和业务候选准备在内存，沿此联合入口得证后把 lineage.chain_boot_ids 喂原纯 sample guard，核 sample 与实际选中 Body99/100/101 及容量后才有资格进入已审批的同事务 DML。候选或 PREPARE 的假设前驱只能用于容量运算，不可加入 lineage。正式 reboot/mono 拒绝仍由实际中央 owner 加 clock 规则。
- 不改变原 project_capacity 和 project_verified_open_capacity 签名/结果及结构验收行为，不给它们添加生产可绕开的时间 flag。新联合方法只复用私有段函数，禁止公开 callback、公开或 caller 构造 _SegmentScan、可跨事务缓存的准备结果或自己传 boot set。测试使用显式 one-shot iterable 对 __iter__/__next__ 计数，证明联合入口只消费一次真实前缀，后继候选时不触碰源。用同一当前状态、短/宽成员以及 exact PREPARE 对拍旧严格容量等值，额外证明 UTC/reentry 使联合法退出；任何容量候选时间/boot 转换均不污染已持久报告。
- Archive package 的 DTO 和私有 _ArchiveProof 只表示在传入 bytes/checkpoint 下通过了此算法。结构上只有 verify_segment 成功后才生成 _ArchiveProof，并保留现有 source exact bytes identity、summary、实际 sealed chain 起点/顺序。未来 owner 独立负责同一数据库 scope/writer snapshot、真实本地 SEALED 路径/文件与物理 checkpoint、正确授权及 singleton；在没有这些前驱的情况下，caller 自送 bytes+checkpoint 或自行构造 frozen dataclass 都不是 durable provenance。任何 writer 运行结论必须来自以上实际 owner 的直接调用；本段保持 PK/ACL、side effects、DDL、P0 和现有 codec 结构路径。

## 冻结的测试和写集

仍仅修改 dayu/packaging/host_store_v3/receipt_archive.py 和 tests/application/test_host_store_v3_receipt_archive.py，合并时由 Controller 处理单作者 README。无新文件生成器、回执版本、boot 持久表或传输改动。重跑原独立 goldens，特别是 split-repair-segment-clock-reset 仍原字节 structurally valid，但历史/联合证据以 HOST_STORE_CLOCK_BACKWARD 拒。补齐 R1 的原 A/A、A→B→C、跨段 A→B→A、零 boot、UTC 回退/等值与错 UTC head，及本版满段、int64 边界和单遍联合真实 proof 的专项回归。明确把 native CLOCK/sample、拟写候选、已提交 raw/SEALED 和 actual writer 生命周期各按证据报告。独立 exact review 后才进代码，正式 writer/真实安装/activate 仍保持原门槛。
