# Host Store V3 共享回执历史 R2 审查修订

R1 计划 SHA-256 25ae22e08199987a18d228f794d479db86b9f8ca9c6f5bbd9c0fc83966365ce3，R1 独立复审 SHA-256 5396587decf42026562c4eab7ae5a85d13e20dcc35d44eef1e1e749478faf27f。R1 确认 M1–M6 关闭，H1 剩一个语句终止发现。R2 SHA-256 c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299，待独立复审。

- 本机真实 SQLite 3.50.4 实测，未耗尽 SELECT 即使回滚并从 Connection.close 返回，也能留下可由另一进程观察的父 main/SHM 锁。R2 按总控裁决将真正的 cursor/iterator 清理写入父 generation 保持期间的顺序。
- 唯一 _history_cursor_v1 登记全部新固定 SQL，S1 私存实际连接，S2/后续处理体只使用该工厂。正常和异常先停用查询、关闭扫描与游标，才 rollback/close，随后完成 inspector 最终检查退出或失败收尾，最后才可释放 generation。无法确认实际 SQLite 末端时不发布或复用。
- 独立 PID 新原生验收故意保留 unfinished SELECT 和半消费迭代，覆盖正常路径与真实子失败。既观察实际 SQLite RO 锁消失，也验证 generation EX 在此之前不能获得。独立 RW keepalive 用于排除同 PID 观测混淆。
- R1 已裁定的独立 FD 子进程、父 generation、启动代码 FD 和 M1–M6 规则照原继承。原证据不覆盖；本轮无源码和运行准入变化。
