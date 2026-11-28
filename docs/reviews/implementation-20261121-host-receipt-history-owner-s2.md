# Host Store V3 回执历史 S2 实施记录

本记录绑定已验收 R2 计划 c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299、令牌 ID 附录 5cc138c43ed2d0d97825d3398d846f6b95b4a31d9f7f7e849157e159438a9310，以及单一代码基线 70fa298dd1d021203f7199f9c5bebf36486ab377 / 09b6c80510cfc29ec13b35901bbcb2e702abc7ee。S1 的安装和实物进程证据为 controller-s1-validation.json，SHA-256 df037f73dca6afa1ba5abfed98089a5d1ff81bde14f79b9d06f8e06e3011f637。本记录保留独立复核中的首版候选，迭代器退出后诊断存在待修审查项。

| 改动路径 | SHA-256 |
| --- | --- |
| dayu/packaging/host_store_v3/receipt_archive.py | d17d6a543f8e168ac4d732ca9ed848a1d935971c1976cd36868cf1678a37cf0c |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 54427339f12b6f2068d3ad7871437dd2f18f7de58d09e9fe20895d64166859be |
| tests/application/test_host_store_v3_receipt_history_owner.py | a09e7757d18304776ac2e573e09cfd2fcdf58dd439623e223f91c36b48e585f7 |
| tests/README.md | f5e97a133e7b4377d47ade66639363a762d48c6998a1133070661f9c04555f9f |

## 实施

- 复用同一 S1 generation、实际 SQLite 只读事务、登记游标和独立 FD 进程。依序直读全部 P15、两类原实物和 106 列活段，不使用调用方提供的 checkpoint、原档、W19、BEGIN 或其他连接。原四数组和三索引验证通过后才保存各 wrapper 受证原跨度，无第二份全档字节。
- 同一次完整扫描核对原链的序号、前驱、SHA、UTC、boot、成员唯一性、跨档 token 身份和实际 wrapper/index 计量，最后与 W19 核对。当前范围的 SQLite 行上限保留原 33,722,544 字节扩容 wrapper，并为 106 列的物理记录头和 hex 文本开销留位，单段仍受原 65,536 条和 1 GiB 限制；资源失败不回退到部分结果。
- 历史 lookup 有 ordinal、操作身份、实际 32 字节 token ID、清理意图和闭区间五类。读实物 SEALED 重新核原 pin 并解选中跨度，读 LIVE 从同一快照重核原 106 字段。记录与迭代受同一 owner 生命周期管控。查询后由 S1 完成真正 SQLite 收尾、子进程最终复核及 generation 退出，方可由其后续调用方交付结果。完整历史字节和查找表随 scope 释放。
- 只认原 INIT、REWRITE、STRIP 的实际定义链，按同次原 scope 及存档原结果核历史 VERIFY2 报告，再匹配 W19 的真正最新定位、位图和 M。保留未定义事务历史坐标的原限制。合法 ROTATING 核全链、实际 PREPARE、前驱、实测前缀计量和原 T，正常物理退出后报 BUSY。查询不打开当前未封档附件或修改任何文件。

## 首版候选的实际验证

- 较早 Darwin 原生实现 49 项通过，已保留 s2-darwin-probe.log，SHA-256 2b24bb94ba81c8afdce9dfe372c18e4b8bae02f5b7704660639d2190。首版候选原生文件 51 项通过，含既有 S1 的 27 项。显式 Pyright 0 errors/warnings/informations，Ruff 和 git diff --check 已通过。
- Darwin 聚焦聚合实际退出 0，255/255，97.51s。log SHA-256 6680b12e4d5a2dce14d5d762ed937991bc92715919bb3393d5d9a130cf47ab3a，XML 8acea51e11624188ceff769f8861a89d08e354a8f5f7972bd2afcfb5cd41d728。
- Darwin 全受影响聚合实际退出 0，1490/1490，0 失败、错误或跳过，333.22s。log SHA-256 c904f6f70d9472db817642bce1154612baa58eeda3e423202e1e6691c3073e5a，XML 1de489480fa70fc4efbee7fe5e1ceddde6a052e41bdfd250ddd78c58433c9b96。新增或修改的可执行行覆盖 archive 31/31、handler 283/294；整文件分别为 1128/1137、2657/3067。实际 coverage JSON SHA-256 d0bb8122ebba0072840f2fe1fbbc2ce3ac715b0de9073d4d6cf468d7d8bec138。
- Linux 原生会话 57668 实际退出 0，51/51，10.06s。运行于 UID 1000、CPython 3.12.13 和 SQLite 3.46.1，使用已核本地镜像 57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de 和只读挂载的四个内容 SHA 相同的独立候选树。实际任务容器 eee36d7b4c99 已查询不存在。完整运行时依赖和实际结果见 log SHA-256 9e99499b04cdcea7a3159e9a3504309f5680d20b69d16830224c8a2ca30837cf。以上数据专属于首版 source pins。
- 原生主夹具在实际 scope 中提交原 INIT、REWRITE、重建父端后 VERIFY2 和 STRIP，然后用独立冻结结构 A0 写两段实际 SEALED/P15 与非空 OPEN。真实 WAL keeper、全新 broker PID 和原 exec inspector 同时实际参与。跨档 BEGIN、后档 FAIL 与活段 REPAIR/COMPLETE、零持久表写和稳定实物元数据均有证据；文件读取可推进 atime。首段测试使用真实 PREPARE owner 的持久提交，后续段 PREPARE 与 FINALIZE 是合成的原生结构读取证据。33,688,579 字节扩容结果使用原结构测试向量。
- 本次实际源码十叶 D10 从 3906598f19dad83787274ba1a5a3bae1eb20e4414aa86f13e39bc061ffbf006a 到 de1b854145d4cda17d1bcf6237729999bf07b8e0f67b96bb5c9995c835890595，独立与 HEAD 原文件比较仅第 5 叶改变。原 authority 五件实物与旧 90 项清单的独立物理复验由总控记录。安装本候选 wheel 的单独复验尚待实施。

本单元为 S2 私有实物历史组件。当前仍有 9 个既有注册读取。其余 6 个读取、真实后续段 PREPARE/FINALIZE 写入者、broker WAL keeper 的实际装配、运行准入及签名信任仍由各相邻工作单独验收。此次均用合成数据，没有共享数据库、券商或资金 IO。
