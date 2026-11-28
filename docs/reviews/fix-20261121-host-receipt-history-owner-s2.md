# Host Store V3 回执历史 S2 修复记录

本记录绑定独立审查 927a0b249e51b6a6cf5052ca510e22ffd065d821fae8a6c71f550a5f9a242255 的 M1、M2、M3。保留首版实施记录 7df97b0ff1f4c50d7093015e3359eadff5889e40afe9c8c8d00ad80462a4007e 及对应的首版结果。修复关闭状态以独立复核为准。

| 当前候选路径 | SHA-256 |
| --- | --- |
| dayu/packaging/host_store_v3/receipt_archive.py | d82b2a67a7b0d89cf1e06e9296ddff6fa386364d08b7a0fd86346ebcd4dd1975 |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 90340213900ee1b9eb45b55852130044a87bebb6d870cba779dca38e0e777a84 |
| tests/application/test_host_store_v3_receipt_history_owner.py | 6b68de3a67599c4b01028d2668bc9c032279e32cf781643c223f17b0b106e95a |
| tests/README.md | f5e97a133e7b4377d47ade66639363a762d48c6998a1133070661f9c04555f9f |

## 修复

- M1。S2 查询迭代器在原 S1 游标登记和关闭协议上先核 owner 的进程、线程、活动状态与截止。实际跨两档原生夹具保留未读完的 range 与 intent，跨线程及撤销后都拒绝。活范围内自然耗尽继续返回 StopIteration。
- M2。从实际原 INIT/A0 与已核定义阶段折叠当时的 M。每条 non-defining A0 与当时值逐项等值。SEALED 和 LIVE 各自用一条匹配其余原位置、链、索引、根与 W19 的错误 M 回执，验证读取前拒绝。
- M3。所有真正封档都须以 canonical PREPARE 结束。每段的真正 pre-tail head、原 wrapper/index 字节和 operation/status 成员数从同一次扫描取得。原后续段只在 local1 接受 FINALIZE，额外或位置失配的轮转记录拒绝。当前合法 ROTATING 另外核实际 W19 T 后正常结束物理范围并返回 BUSY。历史 P15 和 A0 仅证明实际留存事实。双封档测试使用合成 canonical PREPARE/FINALIZE 实物，首段真实 PREPARE 则由现有 owner 提交。原 serializer 的 wire、索引、域与 golden 无变更。

## 验证

- 当前 Darwin 原生定向 58/58，0 失败、错误或跳过，13.20s。独立真正子进程和 SQLite 文件均为合成验收。日志 SHA-256 6afb126ede69aef62a57f4d73be7815fd8874d69a226cd393d6f72f99139e7a8，XML b5ad02e535ee7cf5a3b70130c14086048ad9c91b8e93d7b0fa2e11a572836265，coverage JSON 98c62d1f0460cc88705a72500ced728b25b22502793d98d91a0ee4a9b8211a80。
- Darwin 扩大回归 1497/1497，0 失败、错误或跳过，330.36s。新增或修改的可执行行覆盖 archive 48/49（97.96%），handler 288/299（96.32%）。完整文件分别为 1145/1155（99.13%）和 2662/3072（86.65%）。日志 SHA-256 e61e4b794ce7b6ed17b784aa08c0186d2523363c98d2e03caed4c300725dcb0e，XML 8eee180cf5836ea4ae789ad0d316fbd1a00249f15af87f9745a3703f28d34117，coverage JSON d5cb3ebbf4ed4bb873d43c61db4867dc6a9361b4eae8ae09be23bee372626774.
- Linux arm64 原生 58/58，11.67s，实际退出 0。UID 1000、CPython 3.12.13、SQLite 3.46.1，现有 Colima 的已核镜像 57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de。容器内核对只读候选四个文件的 SHA，原 Linux 27 个依赖版本清单 SHA-256 f87d908b529371a345ab03c19c2c9c3f06f3fd84228a24a066e8a0d3c0201eb5，pip check 通过。实际容器 e4e41409257c 退出后查无残留，日志 SHA-256 1fb83aa0132c88fe5a51abeab94554a747e90850b0cd5c1e53ffbc126d3f8fdd.
- 显式 Pyright 0 errors/warnings/informations，Ruff 及 git diff --check 通过。源十叶 D10 23b54ddd73baa62e941f6e31eeee5e89851764c8a3d04456a3b3a38f22678e63，较接受的 S1 D10 3906598f19dad83787274ba1a5a3bae1eb20e4414aa86f13e39bc061ffbf006a 仅第 5 叶改变。已用新 nofollow FD 复验原封存 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13 的五件当前实物完整 stat 和原 SHA。原 S1 子进程、传输、quiescence，原 schema、操作契约、原 90 项资产和 O44→Q15CAS 路径在工作树原 Git diff 中相同。

S2 私有历史读取组件保持原 9 个编译读取。其余 6 个正常处理体、后续段实际生产 PREPARE/FINALIZE、装配及安装包实物资格由独立工作验收。原令牌派生、签名信任及运行许可属于后续独立验收。
