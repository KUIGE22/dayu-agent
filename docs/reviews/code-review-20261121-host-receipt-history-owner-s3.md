# Host Store V3 回执历史 S3 独立代码审查

**需修复 · 开放 H/M/L 0/2/0**

审查对象是 S3 独立复算与实物只读证据，基线为已接受的 S2 提交 `e5c7b425901c92f1e5f34e8812b62b9a432d5fb0`、树 `56024ed2584ee47fdd224769239ec38a5d9cb09c`。R2 计划 `c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299` 与 token ID 附录 `5cc138c43ed2d0d97825d3398d846f6b95b4a31d9f7f7e849157e159438a9310` 保持。实际 Git 生产文件与规范 fixture 差异为空。

| 审查文件 | SHA-256 |
| --- | --- |
| `tests/application/test_host_store_v3_receipt_history_owner_oracle.py` | `66cf99590e39f26a2519c19205e0709c08725ff8705b9719b741d45783857666` |
| `tests/README.md` | `edeeb439fc55f20ea63599b86deddf70e5c71a83ead1208227aac3b2d4ee15c1` |
| 初次 `docs/reviews/implementation-20261121-host-receipt-history-owner-s3.md` | `c9692561e3d05fefebcd1794f0abbe663c375b3ce2c726a766e4952042708fe4` |

## M1 真实读根持有期间缺少完整十表的独立 SQL 观测

总控批准的三窗口矩阵要求独立比较全部十表，含 W19、live106 和 P15。Oracle L397 取完整前像，L432–435 取关闭后的后像。子进程确认已经成功遍历并等待主进程放行时，L420–425 只通过独立 FD 子进程获取原文件快照。现有完整 main/WAL 字节和实物属性可支持该时点持久文件没有变化，但这不能充当本次验收明确要求的独立 SQL 现场观察。原实施记录也只声明 SQL 查询前后比较。检查实际 Darwin JSON，只有一组 SQL 表行数，没有持有期间全 SQL 比较。

在收到 `validated` 到发送 `finish` 之间，用现有独立 `_sqlite_rows(path)` 读取全十表以及目录和 user_version，断言与已存前像相同。保留关闭后全量对比和独立进程 raw main/WAL 证据。原生结果记录三窗口等值，保持 SHM 单列。此项是证据缺口，未发现生产读根写业务表。

## M2 预定文件摘要相同仍无法识别新归档或旁证文件

L386 只读一次四个已存在路径，L410、L421、L432 重复对同一组路径调用 `_files`。这些路径稳定且原业务表保持不变时，如果读进程在归档目录创建一个原先不存在的 final、lock 或 pending，现有固定路径的三个快照会完全相同，已经验过的 P15 不会因新路径而变化。现有断言无法证明健康只读操作在两个观察点保留整个归档目录成员集合。

保持原 FD observer 的独立进程读取方式。在读根仍持有及已关闭后分别枚举实际目录成员，与准备完成时保存的四个确切名称进行等值比较。记录三窗口成员等值，并保留已知文件属性与摘要对比。此项是 oracle 覆盖缺口，未观察到实际文件创建。

## 已核证据与边界

- 正常合成夹具先写两段实际 SEALED 与 SQLite P15，之后 oracle 从磁盘封档原字节、原 15 列和归档间前驱开始。独立 CBOR 解析和最短原编码重建 103 项 Body 的封存摘要、三个 canonical 索引成员和各数组域根、归档段自排除根及 P15 实际计数。已有 production serializer 只参与合成实物准备，与独立的期望字节计算分离。原生正例涉及两档、8 个数组根、跨段 BEGIN、实际 3 条活段和 W19 单行，不声称本单例穷举其他索引族。
- 原文件观察另起不连接 SQLite 的进程，通过 nofollow raw FD 读取 main、非空 WAL、原封档和段锁并比较稳定属性及 SHA，避免在 SQLite owner 进程中额外 open/close 同 inode 引发 POSIX 锁问题；SHM 观察单列。S1 既有实际第三 PID 锁和失效游标证据可沿用。
- 同一初版 Darwin 实际 1/1（0.77 秒），原日志 SHA `33b6a12a569e0e17b8d0a948950dd706b0115a2c40752214cd6daec19da59be6`，实物 JSON SHA `9eb27e2b046e4842bcf64fcb29f79d552c598d923ac41c1ddc95941b30205940`。Linux 初版运行及独立回收记录在本次审查时仍待终态，本结论未将其计为通过。原 90 资产及五个权威实物读回记录 SHA `31d8b8240973d3b1b6477dbc3aebb085fbd16f210648d25ff3549b07afd6a5fe`。
- 对实际 broker 子进程启用 Python socket 连接/解析审计拒绝，现场验收仍是私有本地 SQLite 历史组件。无 PostgreSQL 连接或读回证据，不计入跨库业务验收。本次审查不改变 S2 的两份实际 wheel 验证结果。注册读取仍为 9，真实剩余读取、写者和正常运行授权接线保持原范围。
