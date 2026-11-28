# Host Store V3 回执历史 S2 独立代码审查

**需修复 · 开放 H/M/L 0/3/0**

审查对象为 S2 私有历史读取组件。基线提交 `70fa298dd1d021203f7199f9c5bebf36486ab377`、树 `09b6c80510cfc29ec13b35901bbcb2e702abc7ee`。执行依据为 R2 计划 `c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299`、持久 token ID 附录 `5cc138c43ed2d0d97825d3398d846f6b95b4a31d9f7f7e849157e159438a9310` 及主设计 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。已读取作者阶段实施记录 `4d12f53ec87cf902d3bd85c3eb91fe7ca1749dec690747da619c144a0014acba`。下表为本轮审查与独立原生探针实际使用的 SHA-256。

| 路径 | SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/receipt_archive.py` | `d17d6a543f8e168ac4d732ca9ed848a1d935971c1976cd36868cf1678a37cf0c` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `54427339f12b6f2068d3ad7871437dd2f18f7de58d09e9fe20895d64166859be` |
| `tests/application/test_host_store_v3_receipt_history_owner.py` | `a09e7757d18304776ac2e573e09cfd2fcdf58dd439623e223f91c36b48e585f7` |
| `tests/README.md` | `f5e97a133e7b4377d47ade66639363a762d48c6998a1133070661f9c04555f9f` |

## M1 已撤销的 S2 迭代器把未读完的前缀报告为正常耗尽

R2 L44、L56 要求每次推进先核原 owner、线程、进程、活动状态与物理范围，失效后拒绝。冻结候选的两类查询都直接交付 S1 `_HistoryIterationV1`（`runtime_broker_handlers.py:7825,7841`）。正常 teardown 已关闭登记句柄，`__next__` 在 L7311 先走 `_open` 的 `StopIteration`，原生命周期检查所在 L7313 无法触达。候选测试 L1276、L1297 也把这一结果写成预期。在两段真实 SEALED、一个实际 SQLite OPEN 的独立正例中分别消费区间 ordinal 1 和清理意图 ordinal 4，仍有后继。退出使两个句柄都静默停止。调用方继续消费可以误认只包含第一条的列表为完整查询结果。

在 S2 两类 outward iterator 的每次推进入口，先执行真实同 owner 的生命周期校验，后委托登记 scanner。保留 S1 内部原 teardown 及同活动范围内按正常耗尽返回 `StopIteration` 的行为。修复验证需覆盖两类迭代仍有后继、退出后继续推进时的固定完整性错误，以及持有期内正常耗尽。

## M2 已验证前缀能包含与当时定义阶段矛盾的 manifest

主设计 L1188 规定普通与 INTERNAL 回执 key16 回显当时的 manifest，同时保持定义位置。当前 `_history_verify_defining`（L8097–8148）重建 INIT/REWRITE/STRIP，核最新 W19 定义位置、位图和 manifest。`_history_sealed_segments` 与 `_history_live_segment`（L7892–8055）校验链、字段、索引、时钟和轮转处的 M，其余回执缺少当时 M 的核对。

两个独立原生反例保持真实 ADMIN3 和 W19 的 M 不变，只在 SEALED ordinal 7 的普通 RUN_CREATE 或 LIVE ordinal 13 的 CLEAR_BEGIN 换入不同 key16。其后重封各自受影响的 A0 SHA、后继前驱、规范索引/数组/段根、P15 与 W19 head 和计量。两例实际私有 owner 均交付查询范围。形状、计量和 hash 一致无法证明业务字段与活动定义相容。

在 S2 全链核验中以实际经原 decoder 核验的 ADMIN 阶段推进 M，要求每条其他回执的 key16 与其活动 M 相同。拒绝任何一个已封档或活段中的单条错值后才允许交付 owner。正向覆盖 INIT/REWRITE/STRIP 不同 M 后的正常回显，两个负向控制分别重跑。通用归档 serializer、所有原 golden 及原 ADMIN 合同保持。

## M3 可获得违反轮转位置的完整历史

主设计 L1469、L2546 的原轮转顺序为旧段末 PREPARE、FINALIZE 作为继任段第 1 条。R2 S2 明确每个非 genesis 段的首回执是 INTERNAL FINALIZE。L7919–7925、L7989–7995 的判断只核预期位置上的第一项。`HostStoreOperationReceiptBodyV1` 的通用 schema 校验接受任何几何位置中形状正确的 INTERNAL 回执。`_history_sealed_segments` 未要求封档最后是 PREPARE。候选自己的跨段正例在测试 L1123–1145 将两个普通尾分段的确切原生 P15 与 SEALED 文件作为成功历史。

三个单错位原生对照分别在第 2 段 local 2（SEALED ordinal 7）和第 3 段 local 5（LIVE ordinal 13）放入额外 FINALIZE，或用普通 RUN_CREATE 替换第 2 段尾的 canonical PREPARE（SEALED ordinal 8）。保留真正首 FINALIZE、同一 M、真实 SQLite 完整性检查，以及各段/活段重封后相邻链、三索引、根和 W19。三例全部错误开放查询。

在 S2 验收端对所有段执行完整位置判定。FINALIZE 只能且必须出现在非 genesis 段第一项。PREPARE 只能且必须出现在 SEALED 和确实 ROTATING 的末项。对 SEALED 末项复用原 canonical PREPARE 解码与重封，并将 request 绑定其实际前驱、实测前缀 wrapper/index 字节及 operation/status 成员数、当时 archive root 与 M。ROTATING 还要求当前实际 W19.T。历史阶段仅依赖实际保留的源事实，不假定存在历史 W19.T 或真正运行中 FINALIZE 写者。让正向夹具使用真实 canonical PREPARE 与符合原轮转位置的结构 FINALIZE。将三类重封后的错位作为独立负向控制。

## 其余已核事实和复验记录

- 固定查询由登记游标读完整 P15 与 106 列本地行。数量上界保留一条额外行的检测能力，活段无 segment 过滤。SEALED 使用原 verifier 对比回执数组、三个索引与物理 P15，查找只保留轻量短坐标及不可变原缓冲跨度。查询命中重核实物，作用域之外没有新的读回。普通未命中只在完成全链之后出现。持久 32 字节 token ID 查找与 token SHA、raw derivation、H、披露资格无混用。
- 新的核验路径通过同一 S1 只读 SQLite、实际 generation 和已接受的原 FD 子进程。在 scope 内全部五种查询可达。实际重封错 definer、过时 head/counter、跨段 A→B→A、跨 LIVE/SEALED 和 SEALED/SEALED token 重复、缺真实祖先 BEGIN、异段残留等负例拒绝。原生合法 ROTATING 精确分类为 BUSY/ROTATING，假标志拒绝。在外置独立布局中使用真实 ADMIN1/2、重建独立父 owner 的冷验后真实 ADMIN3、两段文件及实体 WAL；PREPARE 使用已验原封存代码生成的合成结构，不能作为后继 FINALIZE 写路径验收。宽段对照物理汇总超过 3300 万字节，原候选单回执 33,688,579 字节另见作者测试。
- 私有 IPC parent/worker 与 quiescence 原 pin 分别为 `6c8881a547b0ce837abf2d448a49dca4e076555bb38e9c6a9251353b932fe129`、`49d649c0f14f54c00a7633797b67f3cb24a866ebfc50471ad07e90930795f0b6`、`72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4`。独立重新从已查验父 FD 双开主设计、候选、备份、两份发布日志，逐件比对原 `final-source-refreeze.json` `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13` 的全文 SHA 与完整物理属性，全部一致。
- 探针和原始日志位于 `workspace/tmp/host-receipt-history-native.47gv_nrx/qa/`。均使用真实 Darwin SQLite、真实隔离文件与合成数据，显式 gate 绑定实际加载候选路径、archive SHA 和 handler SHA。历史 12 项探针 `ac25d46b37be36642057be5a65630dbdcb284e75f12abd7304ad7e9fdf6a8ac6` 通过 12/12（3.09 秒），日志 `s2-native-review-initial-5442.log` SHA `7193bab8c5593b5f1b84faa633df76072afa37002b1391ce891add56f8c2e4a4`。曾允许失效迭代的正常耗尽，故未覆盖本次 M1 的严格断言。M1/M2 严格探针 `cb36fff95c14bd650ab2c64c03480791324a63b1a4d3f6cebe734999d8162e0b`，日志 `s2-native-review-controls-5442.log` SHA `5bb593db8e80b3f4690a0b2daf7c717888c24fa282600b33354606b1505c84ce`。M3 三例探针 `1de9011a46cc35acdb89134b5e89594d66fdfb43e2cda1e18d2f2a6056eaa0cb`，日志 `s2-native-review-rotation-controls-5442.log` SHA `7cddc0bd1415aed0ee5bcb15bc1faee92e9e42febc0e96538c2d131e40252773`。两组严格探针在冻结候选有预期失败，形成上面的具体缺口。
- 此外读回了同一候选的作者运行日志。Darwin 扩大集 1490 项通过（333.22 秒），`s2-darwin-final.log` SHA `c904f6f70d9472db817642bce1154612baa58eeda3e423202e1e6691c3073e5a`。Darwin 聚焦集 255 项通过（97.51 秒），`s2-darwin-focused.log` SHA `6680b12e4d5a2dce14d5d762ed937991bc92715919bb3393d5d9a130cf47ab3a`。Linux 51 项通过（10.06 秒），`s2-linux-final.log` SHA `9e99499b04cdcea7a3159e9a3504309f5680d20b69d16830224c8a2ca30837cf`。这三项回归通过对应原实现与旧期望，新冻结候选需针对修复重新绑定证据。

本次审查覆盖 S2 组件。全组件注册读取仍为 9；后续 6 个业务读取、实际后继段写者、broker WAL keeper 装配及运行准入继续按原边界验收。未更改生产代码、数据库合同、主设计或原回归资产。
