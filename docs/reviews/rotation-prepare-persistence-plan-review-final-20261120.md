# Host Store V3 INTERNAL PREPARE 物理写入及冷恢复计划独立复核

结论 **PASS，开放 H/M/L 为 0/0/0**。适用于已冻结的 R1、R2、R3 合并合同及受限首段范围。实现和验收以此 exact 组合为准。

| 冻结对象 | SHA-256 或 Git 对象 |
|---|---|
| [R1](plan-20261120-host-v3-rotation-prepare-persistence.md) | `a7548302e60697ccfa6cc2aa67b356424a5c7e7e42d118a2312a8731db27a34b` |
| [R2](plan-20261120-host-v3-rotation-prepare-persistence-r2.md) | `c91b86d48f24e23654c8933b11867b6fe4852b9d8484eeedef284a1bca5835cc` |
| [R3](plan-20261120-host-v3-rotation-prepare-persistence-r3.md) | `94848189e0267a88263c47db7044a82bff3ea1a558c4bb2f496f2a9e7170fda3` |
| 独立复核工作树 HEAD 和 Tree | `cfea43315d8b13447616235e4eba18c551b2550d`、`1e4323ccc43d34997a3cb24176f5b91a01f8ca11`，无工作树改动 |
| 正式设计 | `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81` |
| receipt_archive.py | `7d15204e952d12109dcfd4f8fbb69fa4b5a6cb42a0fde7ef2d4c3a6097088eb0` |
| runtime_broker_handlers.py | `1c5f62bff6c416000cccc3303deae6434848fff8718e6fac359de6c317320a81` |
| host_store_schema.py | `78de2d9505231c1e49e0329c1c51172c9342d2b8c510538369692f221fd45be2` |

- 两次实际 live 流读取同一根连接和 `BEGIN IMMEDIATE` 快照。首条 INIT 由外部独立已核原始证据定位，候选前缀由实际 106 列、实际 19 列、空 SEALED 和严格 boot lineage 组成。一次 owner 样本经 verified lineage 校验，单次实际 `k0` 容量判定在固定写入 savepoint 之前。旧 INIT 留在原窄入口，两者共用原固定 INSERT、旧 19 列 `IS ?` CAS、读回和失败 unwind；真正 COMMIT 仍由原 sole owner 完成。归档文件处理从 durable ROTATING 开始。[原容量与持久顺序](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1469>) [原内部权限](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:2546>)
- 冷态仍可验证 65,536 行 ROTATING 的完整历史，复用 history-only 路径。重新计算实际终条之前的 byte/index/boot 和 head，只从保持的 post monotonic 重算新 T。健康 OPEN 给出 None，健康 ROTATING 给出原 exact 已保存 PREPARE。异形、缺尾、此段更早的 PREPARE、重复写分别拒绝；物理四元 UNIQUE 保持原用途。支持此先行首段的 identity-only 有界范围，其他普通业务权限、通用 SEALED/BEGIN 和正式归档 owner 仍有其独立交付条件。[原重启归档](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1471>)
- R2 关闭中间条目类伪装问题。原封闭目录唯一真源，从 RUN_CREATE_V1 至 OUTCOME_RETENTION_PURGE_V1 inclusive，且 exact version 1 / MUTATION。早先的 PREPARE、未知 ID、已知非 mutation 和版本漂移在真实流上均应拒绝。R2 同时明确一次 owner 样本的采集和接受顺序，冷读保持历史回读。[原封闭目录](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/host/host_store_v3_operation_contracts.py:15>)
- R3 关闭越宽的 SQLite 行先物化到 Python 的缺口。266240 是 NORMAL_SHORT wrapper 的两倍加 4096，含 32 项摘要的 UTF-16 lowerhex 额外至多 2048 字节、物理 record headers 及额外标量。约束每个固定 106 列 cursor 生命周期，只降当前 limit，先关闭游标后恢复并回读原值。恢复无法确认时通过原 unusable 路径丢弃连接。

独立合成数据库复核使用 SQLite 3.50.4、实际 b7f5 catalog 及原 106 列投影。UTF-8、UTF-16le 与 UTF-16be 均通过一条普通回执的 32,768 字节请求和 65,536 字节结果（98,925 字节 wrapper）。在同一目录合成副本中临时关闭 CHECK 生成 1,048,576 字节宽的原列后恢复 CHECK，exact catalog 可验且 length() 可见实际长度。266240 限制下同一已缓存的 106 列 SQL 在返回任何行之前给出 native `SQLITE_TOOBIG`，恢复到精确 1,000,000,000 后同连接 SELECT 1 成功。它验证 SQLite 机制。实现后的异常路径、连接关闭和稳定的低初始上限仍按 R3 做集成回归。

另用实际 b7f5/WAL/FULL/FK 在临时合成库提交独立 typed INIT，再以原生产 seal、strict lineage 和原 106/19 SQL 常量演示 OPEN 到 ROTATING。全新 mode=ro 连接看到 exact 两条且无 SEALED，实测 after R/I 为 1952/307，包含前后两个 boot。该诊断使用待实现层之外的原常量和测试占位 T。独立字节构造对照 R1 的 scoped T，mono 为 0、24、1234567890、i64max 时，CBOR 长 40/41/44/48，四个 digest 全部匹配。下一次验收绑定真实生产候选、实际 commit/crash/restart 流与触发条件范围。
