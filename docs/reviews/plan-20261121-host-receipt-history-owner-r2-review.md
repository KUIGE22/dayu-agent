# Host Store V3 共享回执历史 R2 独立复审

**PASS。开放高／中／低 0／0／0。** 本次复核精确 R2 计划 SHA-256 `c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299`，R2 修订记录 `e5a73caf739448e1925ce9224074729f5b7b6e58336de9ebaddf8248e298cef5`。原基线 `f0da483ae04403cc44204aa1df2d8207e80ac8e6`，tree `9e6933fe42f3355781243bd2e5cd613b7bcfe43c`。当前主设计内容 SHA-256 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。原计划、初审、R1 计划、R1 修订和 R1 复审五份历史文件均逐字保留。

## H1 已修订并在计划复审中关闭

R2 第 42–46 行将 SQLite 连接独占留在 S1 owner。唯一私有 _history_cursor_v1 在固定查询的词法范围登记原生游标，建立 snapshot 的 BEGIN、PRAGMA、W19、catalog、归档 checkpoint 和活段固定 SQL 都使用登记游标。直接核查原 _catalog_sha256(cursor) 在给定游标执行原 _CATALOG_SQL 并计算原摘要。R2 使用它及原 catalog 版本／摘要，排除自行创建游标的原 verify_host_store_v3_catalog(connection) 和 connection.execute。S2 与之后固定查询共用受管 snapshot，原连接与游标都不作为处理体或外部调用方的能力。 [原 catalog 摘要与包装器](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/host/host_store_schema.py:755)

正常和异常退出均先停用 owner，结束仍活跃的 scanner／生成器，并关闭受登记的实际游标。游标或迭代器关闭失败留在登记范围。随后 rollback/close 本次读连接，确认实际 statement／读根已结束，再完成子进程 FINAL CHECK／FINISH、有效应答、EOF、exit0，或按原失败路径终止并回收。父持续持有真实 SH generation，直到 SQLite 读根已结束。最后释放 generation，任何退出错误都不能产生结果或复用连接。无法确认读根时保留作用域交由实有 broker 生命周期所有者处理，实施不得用无条件上下文展开释放 generation。

第 62 行验收使用真实多行 SELECT 停在 fetchone 和只消费一步的迭代，故意保留强引用，在正常退出和真实 inspector 子失败中由第三 PID 核 SQLite 的实际 main／SHM 锁、父 RO 进程归属及独立 generation EX 结果。必要时将 RW keeper 放另一 PID，独立观察本次 RO 锁消失时 EX 仍被父 fence 阻挡，然后确认父释放 fence 才获得 EX。原 `Connection.close()` 返回仍可能保留锁的原生反例保留为负对照。该安排能区分实际 SQLite 关根与 Python 包装器状态。

原 R1 的进程级约束完整。额外 DB-family raw FD 只归真实 exec inspector，父持目录/stat-only maintenance 与原 generation，worker 代码源 FD 由原 leaf5 固定摘要绑定。按控制者对 R2 第 26、28 行的一条请求、单读单写与专用读取线程的明确解释，父 stdout 整条响应只由同一个 BufferedReader 读者消费，依次读控制头、原始 n 字节和 READ_DONE。主线程只等待完成、监督截止和收尾。该规则包括 BufferedReader 可能已预取 footer 的情形，避免第二个读者寻找已进入用户态缓冲的字节。

## 关闭状态与交付边界

H1 的首轮跨进程 FD 纠正与 R1 剩余语句结束条件均已写入精确 R2。M1–M6 沿用 R1 已关闭结论。本次范围内无开放问题。可进入 S1 实施验收，S1 交付私有真实物理快照。后续 S2 要在全链核验完成后交付索引查找。生产连接绑定、旧 writer raw FD 生命周期、当前九个已编译读取以外的六体与真实准入另依实际 owner 和既定验收。原设计与已有技术验收继续按其原始证据。

[原独立审查](plan-20261121-host-receipt-history-owner-review.md) · [R1 复审](plan-20261121-host-receipt-history-owner-r1-review.md) · [R2 修订](plan-20261121-host-receipt-history-owner-r2-fix.md)

独立复审落盘 2026-11-21 22:26:07 +0800。
