# Host Store V3 NO_IO 原生事务内核交接

冻结基线为 `O16-Host-NOIO-Transaction-worktree-20261121` 的 `07e186a9469afa78cd98de06cac140a53dbd1549`，tree `17678d4defc684d0f1cd0d936458f8f2eeddf593`。本轮以实际 NO_IO handler 需要的私有持久化内核补齐 A1 源体，仅覆盖 `docs/reviews/plan-20261119-host-v3-receipt-codec.md:85` 对该源体和持久化核的先后限制。正式 A2 调用顺序仍要求真实 44 项操作、三段 ADMIN、实际 bitmap3、安装产物测量与可信准入。隔离 SQLite 验证仅证明该内核的原子性。

## 修改范围

- `dayu/packaging/host_store_v3/runtime_broker_handlers.py`
- `tests/application/test_host_store_v3_runtime_slot_owner.py`

## 子事务合同

- 私有 `_persist_host_store_runtime_slot_reserve_v1` 接收已由原 owner 校验的操作专用类型化物理行投影、原 A0 收据及其物理列、writer 前后记录。持有原有 WAL/FULL/FK 的 `BEGIN IMMEDIATE` 根事务为调用前置。内核只操纵一层 SAVEPOINT，不负责打开库、根提交、授权、导出许可、重发或调用 provider。保持 P0、调度、静态注册、ACL 和 schema 现状。本轮不采纳新 canonical request、result、业务根、事务摘要或键编码，不借用首段 ADMIN 的编码域。
- 在同一 SAVEPOINT 核对 writer 完整前像和 run/sink 新鲜性后写四表。显式插入现行 `runs` 的 20 列，`created/v0` 且 `run_visibility=PREPARATION`，保留原 owner 投影、初始空会话和取消/终止字段。插入现行 `run_outcome_escrows` 的 24 列（以 `dayu/host/host_store_schema.py:203` 原 DDL 为准），`RUNTIME_SLOT_RESERVED_NO_IO/v0`，使用 `bound_parameters_v1` 原 13 项中的 12 项，唯一排除零基索引 7 的 `transaction_now_utc_us`，保留索引 8 的 expiry。沿用 UUID 16 字节、已有摘要文本和原生字段类型，创建与更新时间对应同一 owner 时点。其余 envelope、manifest、sink recovery、terminal 字段保持原初始空形态。
- 写入原 A0 收据 106 个物理列，再执行现有全 19 列 writer singleton CAS。每条写入必须正好影响一行。使用现有中性的 `_open_append_writer_values`、`_open_append_read_writer`、`_open_append_execute_one`、`_open_append_read_receipt` 和原收据/全列 CAS；沿用原有物理转换。前后 writer 保持原定义 tuple、M 与 transform bitmap，epoch 只进一位并核对原链前驱、段内序位和既有物理计数。按固定列顺序完整读回 run、escrow、收据与 writer，包括 run owner REAL 的精确物理值。使用当前 writer 命中清理失败后不可用的机制；若 SAVEPOINT 名称不兼容，沿原逻辑等价处理。使用专用 SAVEPOINT 包住四次写入，首 ADMIN seed/capacity/投影包装器不参加这条路径。
- 校验、写入、CAS 或读回失败，回滚该 SAVEPOINT 中的全部四表变更。回滚或清理失败时按原机制将连接标记不可用，并由根 owner 处置。成功只释放 SAVEPOINT，根事务仍由原 caller 持有。

## 最小原生验收

使用实际 schema 与原 writer 前像，在隔离合成 SQLite 上由测试持有根事务。成功经测试根提交，再用独立只读连接核对四表完整行、链头推进一次和不变的定义字段。注入真实 SQLite escrow INSERT、收据 INSERT 和 writer CAS 拒绝，并用物理读回差异验证回滚。每次失败均由独立连接核对四表与原前像相同。验证无根事务拒绝与发生清理失败时的弃用行为。保留既有收据和首 ADMIN 的回归。测试 fixture 的本地调用只验收组件，不模拟可信 M、bitmap3 或正式 A2 准入。
