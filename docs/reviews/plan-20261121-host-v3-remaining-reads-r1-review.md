# Host Store V3 剩余读取 S1a R1 计划复审

**PASS。S1a 开放高／中／低为 0／0／0。** 复审绑定原基线 `a06ed342b538a517b6d8406cbda92f2e4b09a6b6`、tree `3f1b3158840778ddb6f5ca576a6ebe3fa7f5fa63` 和原设计 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。

| 冻结输入 | SHA-256 |
| --- | --- |
| R1 实施计划，7531 字节 | `5e63badb24a7db36fe15dd4b525332d8eee8debf84aa04f768a46dd8f4f86bfa` |
| R1 修正说明，1278 字节 | `54989e5741b19ca723652d723933a2bb5abc3f2f003a60e420ef895fcfc53e39` |
| 原 S1 实施计划 | `7e95814bcf333fa34a2ccad812cf15542320d29b4e3d65e26c2cb138ce3d5698` |
| 原 HostCancel 样本来源调查 | `7e3f036247c699b7e893b81e9737893e722559564d9a110b2738b2e3e7b0b3ba` |

## Findings

| 原问题 | R1 处置 | 证据与判定 |
| --- | --- | --- |
| M1，原 HostCancel 最大容量夹具 SHA 不闭合 | 转 S1b，原缺口保持开放 | R1 的编译和验收只涉及 StageBody 与其必要编码原语。原 snapshot、三个固定最大容量字节和 156 启动门槛原样追踪。来源调查核实本地已读范围未找到冻结字节，另有 Git tree 无法读取的历史引用。总控持有 S1b 寻源或经真源版本化纠正。 |
| M2，SWEEP 相同键集合 post 根断言 | 关闭 | 保留原 1272 行的 u8 table、u32 长度及计数、实际单列 PK-CBOR 排序、删除后 null。相同实际 PK 集合交换不同载荷，pre 改而 post 恒定。以新实际 PK 替换时 session filter 恒定，pre 和 post 同改。两种独立夹具均在 R1 明列。 |
| M3，Ed25519 生产依赖未固定 | 转 S1b，原缺口保持开放 | 当前纯合同/夹具无签发或验证 provider。后续仍需实际版本化依赖、信任材料和验签 owner。原 Ed25519 原生验收条件保留。 |

## 同合同复核

- 生产范围为原指定中立模块中的 StageBody、必要编解码原语、精确业务根、结果重建及十五项固定向量。原 A0 及既有读取、真实 owner 和磁盘 SQL 保持 R1 已声明的边界。输出编译目录仍为九项读取。
- 逐项复核原 1264–1274 行 14 键、8 operation codes、14 stage codes、子表、nullable 及 row version、lease、failure、aggregate 关系。新闭合角色／状态映射及 result/FAIL 整数长度 framing 是总控采纳的局部编码。原 28 键 snapshot 或 31 字段聚合结果不承担本次验收。BEGIN member 根带实际 session、incarnation、generation 及 canonical member 数组完整字节，明确属于 R1 本地合同，使用已固定的成员排序、计数及大小边界。
- 原 L1252 正例把 protocol code 0 限定在 purpose 3／4 的 pre-ABSENT，对应真实 pre null 及 post 实体 tombstone code 5。现存 cancel 为 active→closing，其余现存为 active→clearing。独立边界测试锁定 ONLINE_PRESENT 拒绝缺席以及 post、COMPLETE 不接受 0。
- 适用的真实 A0 投影在验收中与独立输出逐字核对。Body 的 14 键持久字节、五字段 result wrapper、A0 摘要分层。测试要求对已重新封装的上层 A0 中坏内层值严格失败。SWEEP 使用完整 DDL 顺序及真实单列 PK，验证表序、二进制键序及同一 session filter。按同一 R1 保留原活段、封档及 owner 真实证据供后续读取阶段接线。
- 工作单元边界与原六项读取目标相符，允许立即实施这个有限的纯前驱。目录完整登记、静态身份、准入、实际 high-water 和生产两种状态证明分别与 S2–S4 或 S1b 接受条件相连。无新增 crypto、SQL writer 或新信任声明。

## Open Questions

当前 S1a 无。

## Residual Risk

总控继续持有 S1b 的原样本寻源与正式验签所有权。跟踪入口为源调查 SHA `7e3f036247c699b7e893b81e9737893e722559564d9a110b2738b2e3e7b0b3ba`，其搜索覆盖范围明确。正式六项读取仍经 S2、S3、S4 分别验收。新中立 codec 到正式 S/H/D 的身份依赖仍需绑定原十静态叶和实际安装字节。原生 SQLite 及运行准入由后续真实 owner 验收。

原计划的初审发现见 [初审记录](plan-20261121-host-v3-remaining-reads-review.md)。

复审落盘时间 2026-11-21 19:15:45 +0800。
