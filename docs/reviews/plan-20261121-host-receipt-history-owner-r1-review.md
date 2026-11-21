# Host Store V3 共享回执历史 R1 独立复审

**待修订。开放高／中／低 1／0／0。** R1 计划 SHA-256 `25ae22e08199987a18d228f794d479db86b9f8ca9c6f5bbd9c0fc83966365ce3`，修订记录 `9db05ee5e920a2f92782469de680f598d67fbe518c284a9b074d3d170c2b6180`。基线 `f0da483ae04403cc44204aa1df2d8207e80ac8e6`，tree `9e6933fe42f3355781243bd2e5cd613b7bcfe43c`，当前主规范 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。本次复审限该精确计划与原七项 findings。

## H1 部分解决，高，仍缺明确的 SQLite 语句终止顺序

R1 第 20–28 行把 DB、WAL、SHM 和归档的全部额外 raw FD 放入独立 exec 进程，父持原真实 SH generation，并以经认证的代码 FD 启动 worker。父的新目录/stat 入口避开了原 _hold_maintenance_scope 第 1031 行内部打开数据库 leaf 的行为。子 raw FD 关闭不会再取消父进程保持的 SQLite 锁。R1 保留实际父连接关闭之前的 generation，要求真实第三 PID 检测正常与异常的物理锁。这部分方向成立。

第 20、48 行仍保留内部 raw _connection，第 28 行只规定关闭父读 SQLite 后推进 FINISH/释放，未要求显式关闭本次尚持有的游标与暂停迭代。第 52 行未覆盖该情况。真实 Darwin CPython 3.11.15／SQLite 3.50.4 合成 WAL 检查中，保留一个只 fetchone 的 SELECT 游标。另一进程在显式 rollback 后和 Connection.close 返回后仍观察到 main 与 SHM 的 SQLite 记录锁被持有。只有处置该游标，main 锁才可被探测进程取得，SHM 亦随后释放。SQLite 连接包装器已 close 的事实无法证明原读事务真实结束。若子失败路径一样先释放父 generation，仍可把真实读作用域遗留到下一代。

将这项规则写入下一冻结计划。真实 owner 私有存放而且独占 raw 连接，以一个受控游标工厂登记每条内部固定 SQL 的游标和拥有的 scanner／生成器。正常与异常路径先使接口失效，关闭所有暂停迭代与实际游标，再 rollback/close 本次 SQLite，完成子 FINISH 或异常 kill/reap，最后释放该父 generation。实际代码禁止 cursor 逃逸，内部后续查询仍共享同一个已核快照。加新原生正反例，在未耗尽的物理查询或迭代与子异常场景下核顺序，实际第三进程在父 SQLite 活时继续测到 generation EX 受阻，且 teardown 后可观察该次读连接确实结束。使用已有合成 owner，保持原 keepalive 锁不受本次清理影响。此项由控制者明确裁定为 H1 的剩余条件。

## M1–M6 已关闭

- **M1。** R1 第 43 行只接受 epoch0 seed 为空，合法 post-SEALED OPEN 必须有 actual count≥1，首局部为原 FINALIZE A0 编码结构。实际 writer 尚未交付，使用原合成 closed-branch 参考及真实 SQLite、归档读取的证据界限明确。
- **M2。** R1 第 44 行用同一真实 SQLite snapshot 下带已验证 prior SEALED 的完整 live 扫描、真实 PREPARE 原 Body 与直接前驱、计数、head/UTC/boot/M/archive roots 和原事务摘要，才允许 ROTATING 映射 BUSY。修改前的普通末条加孤立标志明确拒绝。已接受的计划范围允许先读取 prior SEALED，当前 ROTATING 的 final/pending 均拒进入读取或修复。
- **M3。** 第 30–32、52 行区分稳定的协作 WAL 生命周期、调用前侧文件缺失的零 connect，以及期间外部破坏后的失败关闭。后者零业务变更／零响应并保留实际 SQLite 可能创建的证据，方案与本机观测一致。
- **M4。** 第 46 行核最近真实定义 ADMIN、原定义关系与原业务字节/结果/M/bitmap，拒普通同 M 和旧定义指针。当前接受的三阶段 current-five owner 的物理 2/3 并非仅有口头顺序。现有 _admin_pending_body_v1 将阶段 ordinal 明确写为回执 ordinal、固定 segment1 与同 ordinal local position，当前原前缀冷读亦只允许连续 1–3。历史 VERIFY 报告应由原 INIT／stage2 的已持久字段独立验证，保持与当前 scope 以及原 report preimage 同源。这一正例范围限实际已接受的 current-five producer，原 absent-satisfied 尚待后续正式 owner。 [原 ADMIN 原生 A0](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:6025) · [原前缀冷读](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:6139)
- **M5。** 第 38、52 行要求实际 FD 目录项的精确 basename、初次和退出确认，并按 pending 路径任何实际命中做保全拒绝。有效别名负例依本机大小写行为，范围清晰。
- **M6。** 第 20、52、54 行给出 S1 独立的物理快照 helper、原 HOST_STORE_FILESYSTEM_LIMITS_V1 来源、测试 selector 与可证明行为。S2 才在实际完整链校验后交付可查找的 owner。S3 负责集成验收、安装实物和原冻结资产。

同一物理 worker 固定代码 FD、一次仅一条有界 IPC、主线程有截止监督。未来 S2 实际 1 GiB 采用无第二份完整聚合缓冲区的受控传送。父的真实 generation、查询、业务结果与外部准入保持各自原 owner。原九个 compiled reads 仍是当前计数，旧 writer 的同进程 raw FD 生命周期和实际信任入场继续各自受阻。初审、原计划以及已接受的计划来源保持原始证据。

独立复审落盘 2026-11-21 22:21:30 +0800。
