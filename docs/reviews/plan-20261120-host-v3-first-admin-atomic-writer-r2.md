# 首个 ADMIN SQLite 原子写入 R2

补充 [原子写入 R1](plan-20261120-host-v3-first-admin-atomic-writer.md) SHA-256 `ca0decdc2a21b5c4a861e83a8b55e8d502f69dca1d786fa5706ba77b59b5ea74`。基线原隔离树 clean `10da5268bd74aee493088031bb53a40c00dceae2` / tree `525ef07fece2db229443931c08805d14a1203aea`。以下替换 R1 的 seed 语义、局部回滚和两类未确认结果的处理。原写集、106 个物理字段、十九列旧值 CAS、last_transaction 初办候选和正式 owner 的前置均保持。生产不新增流水入口、安装、M 或 PREPARE 例外。

## M1 初办载荷在物理写之前完整核对

在 epoch0 分支使用既有 `_verify_host_store_v3_seed_integrity` 验实际 successor 目录、完整十九列原 seed、零 auxiliary/receipt/SEALED rows、原五表的 ORDINARY 可见性和目标实际 FK + integrity。该函数在同一个当前写事务完成读回；不改变 `query_only`，不复制 SQL oracle。保留受持事务、WAL/FULL/FK、无附加库和主表限定。Python 的 `in_transaction` 只核局部状态，无法代理真正 owner 进入的 BEGIN IMMEDIATE 或授权。实际原 seed 包含 zero `last_transaction_sha256` 并必须等于输入 before。 [原 seed/关系范围](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:836>) [原完整性](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_schema.py:917>) 回归用实际 c07 在 writer 完全洁净且 live receipt 为零时预置 native CHECK 合法的 ghost SEALED segment，确认普通目录和 writer 投影能通过，而真正 seed oracle 在 SQL 写以前拒绝。不得用不合法行或较早 schema 错亡来替代。

首次 DML（含本地 SAVEPOINT）前，唯一接受 `ADMIN_INITIALIZE_OR_VERIFY_V3/1/ADMIN/INITIALIZED` 的原 A0。读 Body key 7 / 15 的确切 bytes。分别调用已有 `decode_host_store_admin_initialize_request_v1` / `decode_host_store_admin_initialized_result_v1`，不得重写规范文法。只有请求 action=1。Body key 6 / 14 分别等于对各原 bytes 计算的裸 SHA-256，拒 A0 已重新封好但其中内容摘要错的组合。

- 请求与结果的 `cutover_execution_id`、`original_predecessor_root`、原 accepted PREPARED 字段相同。原结果 `prepared_record_sha256` 对原请求 `accepted_prepared_record_sha256`。真实未来 owner 另从原已校验的 `HostStoreCutoverOuterPreparationV2.preparation_sha256` 取同字段核验，不能从两个 payload 的自洽证明来自安装或外层接纳。
- Body key11/12/16 分别等于结果 P、Q 和 post M。原请求 P 也等于 key11；实际 after writer M 必须同 Body16。按原 A0、具名字段目前的固定 nullability 和 seed/post mask0，其它类型锁保持。
- Body key8 按既有 `_host_store_admin_initialize_semantic_key_v1(request, result.original_capability_record_sha256, result.original_nonce_sha256)` 逐字节相等。此处只复算原 digest 关联。真实 installed/registry/static M/owner、原 C 与独立外层能力在外层验证，底层不制造其真实性。 [两个现有业务值](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_v3_operation_contracts.py:2936>) [原语义键](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_v3_operation_contracts.py:3255>)
- 原 A0 独立一字节金样继续验证 A0 结构，但无法通过这段 physical ADMIN append。所有合成**正向写**呈现真 130B/320B，P/Q 从确实读回的原五表和重建投影，C 由实际旧备份输出两 SHA，PREPARED 字段来自真实原 codec 校验过的独立合成原包装而非裸整包散列。测试中固定的 M/旧 cap/nonce 等结构材料仍标为 synthetic；不能声称准入。Hostile 分别在完整 A0 包重新封好后破坏 SHA/key8/action/execution/P/Q/M/PREPARED 的单一关联，确保实际到达此 gate、未执行 SAVEPOINT、INSERT 或 CAS。若保留原 normalized C 冷拒绝 fixture，应以实际预先 CURRENT_FIVE facts 建真规范载荷并用真实变更后的 normalized C 作故意不同的来源。该用例标签仅证明冷 projector 拒真实已校验旧变体，不能把逾界 C 当合格业务来源或保留重复 raw test writer。

## M2 固定局部 SAVEPOINT

通过全部写前验证后，必须在已存在的同一真实根事务启动一次固定 `SAVEPOINT dayu_host_store_open_receipt_append_v1`，且仅在其内执行固定 106 列 INSERT、十九列旧值 CAS、完整原物理读回，再 `RELEASE`（不结束外层）。任何已经建立该保存点后的失败，包括 SQLite UPDATE/CAS 拒绝、实际 count/读回错误与失败返回，都要按原错误语义做 `ROLLBACK TO`，然后 `RELEASE`。若保存点自身收束失败或根事务状态不明，标记该连接不可继续/不可提交，唯一 root owner 丢弃并走原恢复。任何失败仍要求 owner 对完整 DDL/应用根事务 rollback；成功和本地 RELEASE 都不能作为 durable 证据。每一条实际 SQLite 语句均用同一 main cursor，不加回调或第二 writer。

以实际 SQLite authorizer 在真 INSERT 后分别拒真实 CAS UPDATE，及在真 CAS 后拒物理读回目标，用清楚的到达证据确认不是更早 SQL 失败。禁缓存导致存续 SQL 未重新经过 authorizer，或用原可验证的同量安全手段。撤掉 synthetic fault 后在同一根事务看到保存点前原 seed，回执零、writer 十九列原值。额外独立负例可以有意保留 synthetic **已重建** 根事务，在本地失败后提交该根并重新冷读为 epoch0/零 receipt，直接检出旧 “UPDATE 失败了还能把孤立 INSERT 提交” 缺陷。正式 owner 仍不走这个测试分支，必须根回滚恢复 version0 原五表。挂于同一真实 worker 的 DDL/INSERT/CAS/实际 COMMIT 切点和原 C 保持 proof 范围。

## M3 已知 COMMIT 与未知结果

若同一个原 parent **已确知** COMMIT 完成，且只丢了 APPLIED 回复，原 held association 保留。独立、正确物理回读 durable result bytes 加 exact receipt/writer/C facts 后，该父在同一个实际 connection scope 上可调用已有 `complete_committed`，以后只由原私有 wire 处理应答。没有第二次业务写。

若 COMMIT 确实未知、worker/parent 已死或不再能持原归属，则关闭原 connection，只有现有 service-manager 新启动的父／新 socket／fresh VERIFY 能在重新证实的维护/安装与独立 durable origin 范围内恢复。它匹配原 execution/P/PREPARED、原 scope/C 和确切历史 receipt，才调用已有 `complete_verified_readback`，与当前不同的 fresh cap/nonce 分离。没有重复 COMMIT 或草率认领旧值。合成实际 COMMIT 后直接退出且无 ACK 正是第二类的物理可行性证据。本切片不实现或模拟生产 wire 的最终 APPLIED/ALREADY_APPLIED_READBACK。 [原持久读回](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1340>) [重启处置](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1344>)
