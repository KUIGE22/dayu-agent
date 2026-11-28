# Host Store V3 回执历史 S2 独立复审

**通过 · 开放 H/M/L 0/0/0**

本次复审覆盖 S2 私有历史读取组件，基线为 `70fa298dd1d021203f7199f9c5bebf36486ab377`（树 `09b6c80510cfc29ec13b35901bbcb2e702abc7ee`）。原审查 `927a0b249e51b6a6cf5052ca510e22ffd065d821fae8a6c71f550a5f9a242255` 与原实施记录 `7df97b0ff1f4c50d7093015e3359eadff5889e40afe9c8c8d00ad80462a4007e` 保留首版事实。本复审读取并绑定作者最终修复记录 `4abb3001d50f9ccc4d6708c7a618ee8ee1a876e7f70adf07306859bf17b4ce40`，以下是与磁盘及独立运行一致的候选 SHA-256。

| 路径 | SHA-256 |
| --- | --- |
| `dayu/packaging/host_store_v3/receipt_archive.py` | `d82b2a67a7b0d89cf1e06e9296ddff6fa386364d08b7a0fd86346ebcd4dd1975` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `90340213900ee1b9eb45b55852130044a87bebb6d870cba779dca38e0e777a84` |
| `tests/application/test_host_store_v3_receipt_history_owner.py` | `6b68de3a67599c4b01028d2668bc9c032279e32cf781643c223f17b0b106e95a` |
| `tests/README.md` | `f5e97a133e7b4377d47ade66639363a762d48c6998a1133070661f9c04555f9f` |

## 原审查问题结论

| 问题 | 复审结论及证据 |
| --- | --- |
| M1 迭代器撤销被报告为正常耗尽 | **关闭。** S2 私有 `_OwnedHistoryIterationV1.__next__`（handler L7623）先校验当前 owner 寿命，再委托原 S1 登记与扫描。实际双 SEALED、独立只读 SQLite 下，range 与 intent 均留下真实后继，跨线程和退出后推进均报原固定完整性错误。同线程活动 scope 内进度保留，正常耗尽两次均产生 `StopIteration`。原 S1 teardown 无行为变更。 |
| M2 普通回执能使用与当前定义阶段矛盾的 M | **关闭。** `_HistoryLookupV1.add` 顺序约束非定义项 key16 与前项当时 M 相同，定义项仍只能由实际 INIT/REWRITE/STRIP 顺序前进。完整原定义链由 `_history_verify_defining` 在 owner 交付前复核；W19 定位、位图、最终 M 仍绑定实际末次定义。独立正例上三次真实 ADMIN 各自产生不同 M。已封档 RUN_CREATE 和 LIVE CLEAR_BEGIN 的两例单字段篡差各自重封前驱、索引、根、P15 与 W19，同一原生读取均给出确切的 `HOST_STORE_RECEIPT_HISTORY_INTEGRITY_UNTRUSTED`。 |
| M3 轮转回执位置与同段前缀未完全绑定 | **关闭。** S2 全链要求非 genesis local1 的唯一 FINALIZE、SEALED 或实际 ROTATING 末条的唯一 PREPARE，排除 OPEN 中的 PREPARE。角色判断检查实际操作、版本、类与结果。SEALED verifier 的同一次原数组扫描提取末条前真实 head、wrapper/index 实长及两个成员数（archive L2466–2493）。handler L7950、L7968 把这些事实、原 archive root、当时 M 和 prior boot 绑定到原 canonical PREPARE；实际 ROTATING 另外校验当前 W19.T。独立原生对照中，普通替换尾 PREPARE、额外 FINALIZE 在已封档和活段各一例、只有先前 wrapper 字节计数加 1 的已规范重封 PREPARE 均以固定完整性错误拒绝。独立正例保留真实范围中的两段 canonical PREPARE 和合理结构新段首 FINALIZE。 |

## 实物与原有约束

- 独立 Darwin 探针绑定实际代码文件路径、archive 和 handler 两个 SHA，`workspace/tmp/host-receipt-history-native.47gv_nrx/qa/test_s2_history_rereview_native.py` SHA `ad2993c7d0cb8abab4ef47dbe4e9a17f0d62785950c9aeb92457188934dbd6c4`。实际 18 项通过（4.41 秒），原始日志 `s2-native-rereview-9034.log` SHA `019e2adcd6a9410a3f1a853df568cbc1c972f4e71e53081c39f8c02fd2284b9c`。全部用合成数据和真实隔离物理 SQLite/SEALED 文件。整矩阵复验全部五类查找、原 stored token ID、33 MB 以上活段、全链完整性及正确 ROTATING。复验前后实际 SQLite 行、已封档和段锁名、稳定元数据与原字节一致。
- 已复读同一候选作者终态证据。Darwin 1497/1497（330.36 秒），日志 SHA `e61e4b794ce7b6ed17b784aa08c0186d2523363c98d2e03caed4c300725dcb0e`，XML SHA `8eee180cf5836ea4ae789ad0d316fbd1a00249f15af87f9745a3703f28d34117`。Darwin 定向 58/58（13.20 秒），日志 SHA `6afb126ede69aef62a57f4d73be7815fd8874d69a226cd393d6f72f99139e7a8`。Linux 58/58（11.67 秒），日志 SHA `1fb83aa0132c88fe5a51abeab94554a747e90850b0cd5c1e53ffbc126d3f8fdd`。作者报告显式 Pyright 零诊断、Ruff 与 diff check 通过。新增或修改可执行行覆盖 archive 48/49、handler 288/299。
- 与基线比对原通用 serializer、分支/读取/头/索引/唯一性/检查点/boot 逻辑的 AST，未发生规范变更。原测试 fixture 路径及 S1 三个已验助手未改。S2 准备尾前事实只作为私有证明，通用结构 codec 仍可验证不符合 S2 运行态位置的独立结构材料。原主设计、候选、备份和两份发布日志均重新通过独立父 FD、nofollow 双次打开、路径与 FD 完整 stat 和原 SHA 验证，对应源封存 `501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13`。实际主设计 SHA 仍为 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。
- 此结论只验收本次 S2 源码和组件。安装 wheel 的实际路径复验将在控制方冻结两个安装实物后执行。注册读取仍为 9，尚有 6 个常规读处理体。原真实运行准入、生产中后续段写者、真实 token 发行/鉴权和 broker WAL keeper 装配仍由相邻范围交付。
