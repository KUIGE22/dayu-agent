# Host Store V3 剩余读取 S1 初始计划审查

**FAIL。开放高／中／低 0／3／0。** 本次审查对象为 [S1 原计划](plan-20261121-host-v3-remaining-reads.md)，SHA-256 `7e95814bcf333fa34a2ccad812cf15542320d29b4e3d65e26c2cb138ce3d5698`，11163 字节。基线 `a06ed342b538a517b6d8406cbda92f2e4b09a6b6`，tree `3f1b3158840778ddb6f5ca576a6ebe3fa7f5fa63`。原设计 SHA-256 `89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81`。总控批准以纯 codec 和独立 fixtures 补齐必要前驱，S2–S4 的六个读取保留后续独立验收。

### M1-转 S1b 待修复-中-HostCancel 原清单无法同时重现冻结 SHA

- **位置**　计划 S1.1，原设计 1244–1250 行。
- **问题类型**　合同证据冲突，原计划验收前像不可重现。
- **当前写法**　从文字清单生成原三个 fixture，要求同原任命的长度及 SHA。
- **反例与直接证据**　我用独立 RFC8949 emitter 编码原字段。原 28 键顺序等于按编码长度及字节排序。原 snapshot 的长度 10434 重现，SHA 不同。令 member_count 为真实 n 时四个 result 长度全部重现，三条指定 SHA 均不同。若把原文“all uint ... count ... fields”也施于 member_count，四条均多 7 字节，与长度和 member_count 语义再冲突。计划编写者独立复算得到相同结果。原基线未跟踪三个指定 fixture。
- **影响**　依当前清单所得精确生产字节无法同时满足原序列和 SHA，不能据长度放开最大156的启动门槛。
- **修复与验证**　保留三条接受 SHA，寻找原精确字节和对应值清单，再做生产 encode/strict decode 双向逐字比较。若当前仍只有文本，拆出可独立执行的 StageBody 前驱作为 S1a，保留 S1b 的冻结验收条件。禁止重签、换域或删验收门槛。
- **修复风险**　中。**严重程度**　中。

| 向量 | 独立复算字节数 | 独立复算 SHA-256 | 原设计 SHA-256 |
| --- | ---: | --- | --- |
| snapshot | 10434 | `bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd` | `bcf3065e386939c9608e44c2ae6f91f90c6fde6ffd8f1b6b7f57cca6709bb488` |
| n154 | 64731 | `389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b` | `180bb0b2f480985ed610755d4e35616646357b42025e5fe2c7b0a9fbea1e1693` |
| n155 | 65075 | `a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d` | `5c75b256a2ea17d13d1734ffcffab2a9c8771eb0d731c47d563f8b8e1f4ec217` |
| n156 | 65419 | `cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8` | `9e918e348d0329371a348e217f74fe9dcc5b93dc753a92dbe97bf6a0331391e1` |
| n157 | 65763 | `5268ab223c9fa8b3b4854aaf7fe3b15a0d6209e41120ca6cf206175ea52874f0` | 仅用于超界拒绝 |

### M2-R1 已修复-中-SWEEP 同键集合交换的 post 根断言与原投影冲突

- **位置**　计划 S1.4 及 S1.5，原设计 1272 行。
- **问题类型**　测试要求与精确根定义不相容。
- **当前写法**　原文要求交换两个物理 id 时前后根均改变。S1 登记按原设计复现向量，同时保留 post 中同一集合的 CBOR null。
- **反例与直接证据**　两个相同 session filter 的行交换 id 时，完整 pre 行与主键配对发生变化，post 是同一个排序后的 `(table,[id],null)` 集合。独立按原 framing 复算的 base/swap post 摘要均为 `3ca1b662596adf711edce39535a052635f2cdab06518171af8bb9bda61e9abe6`，pre 摘要分别以 `22ef554d` 和 `6b9b0a95` 起始。把某个 id 替成先前未出现的真实键，post 变为 `bedbf8264f538c9b2c593c7cbd9d4bcdd23ad3e9e272a6a1a6b443058c2821f8`，pre 同时变化。
- **影响**　把逻辑上不可能的断言作为验收会诱导增加行值、顺序或 filter 到 post 根，改变原持久合同。
- **修复与验证**　保持原 framing、每表 PK-CBOR 字节排序、post null。原行置换验证排序不变。交换同集合键关联时只要求 pre 变化且 post 不变。另用保持 session filter 且替换为新实际 PK 的向量验证两个根均变化。对实际 SWEEP 各用至少三条 pending/outbox。
- **修复风险**　低。**严重程度**　中。

### M3-转 S1b 待修复-中-Ed25519 生产验签依赖无已冻结入口

- **位置**　计划 S1.1、S1.5、S1.6，原设计 1246、1294 行。
- **问题类型**　依赖及正确性边界未冻结。
- **当前写法**　用固定测试 key 证明实际 Ed25519 验证，同时写集仅允许新增纯合同/fixtures/test，当前计划未给出实际 Python 运行供应者或类型边界。
- **反例与直接证据**　基线 `pyproject.toml` 和 `uv.lock` 都无 Ed25519 运行库，生产 Host/contract 中无既有实现。原设计定义的是已授权 supervisor 签名及已校验信任清单，结构 fixture 的 `g*64` 不具真实验签资格。测试环境隐式依赖或临时调用系统工具无法证明发布包拥有同一实现。
- **影响**　实现可能退化为签名字节形状检查并当作可信，或引入未受审的运行时依赖。
- **修复与验证**　S1a 仅承担受限结构及已明确需要的原原语，不纳入快照验签。后续 S1b 独立绑定实际 provider、包依赖和类型所有权，并运行有效签名、篡改签名和错误公钥认证测试。
- **修复风险**　低。**严重程度**　中。

## Open Questions

- 原设计 1252 行的 absent replacement/maintenance BEGIN 真前像无 session 行，而 code79 的 `state-before` 是非空 uint。现有拟议 1–6 都是实体状态，tombstone 是后像。R1 应显式钉住前像缺席编码、适用目的和 pre null／post tombstone 的关系，并用正反例锁定。ONLINE_PRESENT 缺席应失败。
- 角色／状态整数映射和 FAIL 数值 framing 是当前窄提案。需由总控明确采纳后进入候选。结果域中 op 长度前缀与现有结果域方式及原设计 1274 行相容。业务根 count 和明确的空根与 1272 行相容。两项均应纳入独立黄金。

## Residual Risk

- S1a 维持九项已编译读取。先用原业务夹具/原 A0 明确证明内层结构后，才能把完整读体交给 S2 真快照。S2 仍需实际 verified OPEN/SEALED cut、原 owner 死亡事件高水位、连接准入，以及历史 archive 身份，于后续 gate 追踪。
- 原十静态叶保持。新的中立 codec 到未来 S/H、D 的确切依赖要在投入真实读取前单独验收。守住独立下游 fixtures 的依赖方向。

## 审查方法

核对原 L1211、1244–1252、1264–1276、1294、L1322、实际 receipt_archive 的 operation/purpose/result 矩阵、固定 DDL/目录、包依赖和真实读取边界。针对两种字节冲突用独立计算复现。按总控限定审首个纯编解码单元，六项后续读体仍用原顺序与各自的权限、资源和原生验证。生产未改。

审查落盘时间 2026-11-21 19:12:34 +0800。

## R1 复审处置

原计划结论保持 FAIL。后续 [R1 计划](plan-20261121-host-v3-remaining-reads-r1.md) SHA-256 `5e63badb24a7db36fe15dd4b525332d8eee8debf84aa04f768a46dd8f4f86bfa` 缩为独立 S1a，经复审 PASS，当前开放高／中／低 0／0／0。M2 在 R1 复核关闭。总控持有 S1b 中仍待处理的 M1/M3，原冻结摘要和验签资格要求继续有效，样本寻源记录 SHA-256 `7e3f036247c699b7e893b81e9737893e722559564d9a110b2738b2e3e7b0b3ba`。明细见 [R1 复审](plan-20261121-host-v3-remaining-reads-r1-review.md)。
