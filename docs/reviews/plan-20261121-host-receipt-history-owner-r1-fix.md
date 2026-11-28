# Host Store V3 共享回执历史 R1 审查修订

原计划 SHA-256 352c42d8eaafb19be6a8741d5ab031ad711a2fb474637a2cc4ed1cc4a0650856。独立审查 SHA-256 a8f6148bff8ce5e8a81e7dac67cb718d5aa8b1b3322da64b1c2be702210a3abb，原开放 1/6/0。R1 SHA-256 25ae22e08199987a18d228f794d479db86b9f8ca9c6f5bbd9c0fc83966365ce3。总控裁决如下，修订等待独立复审。没有提前判定 H/M/L 已清零。

- H1 将所有 DB/侧文件 raw FD 放在真正独立 exec 的受证只读 worker。父保留真实 generation 至父 SQLite 关闭。原维护路径新增私有目录/stat 入口，保留旧调用者原 raw FD 行为。安装 worker 源 FD 按 handler 固定摘要核后运行。原生正例须观察真实 POSIX locks 和子被杀后的父 generation；旧 first-SEND、NO_IO、legacy/ADMIN raw FD 共进程问题由后续 runtime SQLite 生命周期工作单解决，继续阻断实际 broker admission。
- M1 仅接受原 epoch0 空。其余 post-SEALED 的首局部回执采用原 FINALIZE 结构，保留原 DDL 和 WriterRecord 约束。
- M2 核实际 prior SEALED 与 live 全链、实际 PREPARE/前驱/计数/原事务摘要后才返回原 BUSY，当前 ROTATING final/pending 未打开。
- M3 区分合作保持源文件和打开期间外部破坏；后者在物理后验拒绝，保留实际 SQLite 文件证据，无回复、业务写或修复。
- M4 W19 定义指针只认链内最近真实已提交 INIT/ADMIN，核实际阶段业务结果与 M/bitmap。普通同 M 与旧定义拒绝。
- M5 实际原目录 FD 流式核精确 basename 并重核，另保留并拒绝任何规范 pending 查找命中，包括大小写别名。
- M6 S1 私有真实物理快照可独立原生测试，只在 S2 全链验证成功后构造完整 history owner。S3 按原范围复核集成和冻结资产。
