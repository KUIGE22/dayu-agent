# Host Store V3 首办容量与 INTERNAL PREPARE R2

本补充以原 [R1](plan-20261120-host-v3-rotation-prepare-genesis.md) SHA-256 `811f6af3591bfd13a9e51c50c32f61487ddf831401c8fe4233171e814ba3cacb` 为基线。R1 文件和工作树保持冻结。代码写集、首办的两个精确当前样本 forecast、同一个 strict joint、既有 B1a/末段空流与 106 列真实验证、24/2^32 等 UTC 宽度以及原字节/摘要金样维持。实际使用该 HEAD 的已接受容量后继 SQLite catalog `b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626`，继承原 c07 的 seed/已激活几何，使用实际 `verify_host_store_v3_seed` 和 `_V3_CATALOG_SHA256`，无数据库 schema 或数据变更。 [真实库 fingerprint](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:13>)

## M1 规范请求必须满足当前段可实现的严格几何

R1 的 `oi,ti<=n` 与模糊 "至少一个份量" 改为真归档约束。精确 `0 <= ti <= oi <= n <= 65535`；在 n>0 时 `R >= 602*n`、`I >= n`。R/I 原上限仍 1073741824，并要求 `R+I+outer_byte_count(n,oi,ti) <= 1073741824`。用现有 serializer `outer_byte_count`，不复制数组头算法。段号 `segment_id <= first_receipt_ordinal`，且 `segment_id == 1` 当且仅当 `first_receipt_ordinal == 1`。每个已封历史段至少一条，归档验证仍从 #1 连续核原 snapshot，几何成立不足以证明物理历史。在 codec 统一执行这些值域，不在未来 wire 分支中宽松解码。n=0 仍只允许 exact epoch0 seed 内部 math forecast，五个计数和原头全部 zero。

补边界控制用 `n=65535, segment=2^63−65538, first=2^63−65536, pre_epoch=2^63−2, R=1000000000,I=20000000,oi=ti=65535` 和合法摘要/boot，产生预报 local65536/global2^63−1 和实际 schema 最大宽度 176/76。该向量仅核精确大宽度，由 native serialization 独立计算；真实流和 cap 选择由 strict 原算法负责，它不兼任合格 SEALED/OPEN 证据。负例包括 n=1/oi=0/ti=1、R=601*n、I=n−1、每个总数合法但加真实 outer 后越过 1GiB、seg2/first1、seg>first；A0 即使可重封也拒这些关联。 [原归档外头](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:1633>)

## M2 区分物理 archive root、受证 checkpoint 与提案的作用域根

request key9 改称 `prior_archive_root_sha256`，只有其字段名和解读精确化。该值直接来自当前 writer 的 `receipt_archive_root_sha256`，本切片不从 raw 32 bytes 推断有独立核过的 SEALED 行。原规范 seg1/key9 zero 与后续正段 key9 nonzero 门保持。未来实际 active PREPARE 必须在同一个 held writer scope 经过已接受完整 history scan，拿最后一个确切核对过物理 checkpoint 的 `segment_sha256`、累计全局 ordinal、boots 与当前 OPEN range，并与物理 writer root/active segment/first 做逐字段绑定；非第 1 段没有该连续真实证据的生产 owner 禁止 dispatch，而 typed producer 可以进行纯字节测试。首办 prior/live 均空，所有 goldens 不变。 [物理归档链接](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:1969>)

R1 的 Body11/12 domain+map 是本轮新增而请求复核的**特定 INTERNAL 字节合同**，原 A0 只规定这两字段的 wire 类型与整体位置。PREPARE 的受影响业务范围仅该段 OPEN→ROTATING 的逻辑 cut，不读写业务五表。根声明 pre/post logical rotation 区间与态；原后置计数和链头由 future 已核原 A0 及真实物理 CAS 独立得出。其字节依赖顺序与 R1 一致，不增加 A0/DDL 列或重定义其他 operation roots。
