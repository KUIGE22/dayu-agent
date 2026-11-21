# Host Store V3 回执历史 S3 验收记录

验收绑定已接受的 S2 提交 e5c7b425901c92f1e5f34e8812b62b9a432d5fb0、tree 56024ed2584ee47fdd224769239ec38a5d9cb09c，R2 计划 c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299 及持久令牌 ID 附录 5cc138c43ed2d0d97825d3398d846f6b95b4a31d9f7f7e849157e159438a9310。S3 新增独立验收测试和使用说明，生产路径沿用已验收的 Git 字节。

| S3 改动路径 | SHA-256 |
| --- | --- |
| tests/application/test_host_store_v3_receipt_history_owner_oracle.py | 66cf99590e39f26a2519c19205e0709c08725ff8705b9719b741d45783857666 |
| tests/README.md | edeeb439fc55f20ea63599b86deddf70e5c71a83ead1208227aac3b2d4ee15c1 |

## 要求对照

| 验收项 | 实际证据 |
| --- | --- |
| 两段实物的四个数组根、三个索引和 P15 | 新测试用独立 CBOR 读写和 SHA，从两个实际 SEALED 文件读取原 A0、复算 Body 摘要，并由原字段重建、排序三个成员数组。对照原字节后再算各数组域、段根、前驱和全 15 项 SQLite 投影。此实物包含 clear family1 与跨段 BEGIN，其他索引族的字节对照见既有独立 A0 黄金测试。 |
| 实际 SQLite/W19、原回执和文件零持久写 | 真合成库、独立 broker PID、实际 exec inspector。查询前后独立 SQLite 连接核全部十表、原目录和 user_version；实际 P15 有 2 行、W19 有 1 行、LIVE106 有 3 行。独立无 SQLite 连接的 FD 进程在查询前、持有读根期间、关闭后核主库 335872 B、非空 WAL 4152 B、两档原文件及段锁的 SHA 和稳定属性一致。测试前以同值 SQLite 元数据提交生成非空 WAL，并核对全表和 user_version 等值。 |
| 单列 SHM 的采样和真实退出次序 | 新测试记录三次原 SHM 字节与属性，本次三次内容 SHA 恰好相同。S1 核原生 SQLite 锁时覆盖了只取一行的游标、部分迭代、真实子进程 kill、第三 PID 的 SHM 读锁及 keeper 独立观察的 main 读锁、先关实际 SQLite 根后释放 generation。独立原生 teardown 对照证据 SHA-256 9ac7da2dc866dc893c2dc2687d88fa5246039c2dd6d5228b6adad9c3a5959e1b。 |
| PG 零业务写的适用范围 | 本私有历史组件的现场数据路径仅使用本地 SQLite 与物理文件，独立 broker 子进程安装了 Python socket 连接和解析审计拦截并完整成功退出。本次未连接或检查 PostgreSQL，未进行外部 PG 表读回；跨库业务路径留待实际相邻处理体验收。 |
| 两平台及受影响回归 | 沿用相同生产源码和原测试的 Darwin 1497 项、Linux 原生 58 项、独立复核 18 项。Darwin log SHA-256 e61e4b794ce7b6ed17b784aa08c0186d2523363c98d2e03caed4c300725dcb0e，Linux 1fb83aa0132c88fe5a51abeab94554a747e90850b0cd5c1e53ffbc126d3f8fdd，独立日志 019e2adcd6a9410a3f1a853df568cbc1c972f4e71e53081c39f8c02fd2284b9c。受影响范围含原归档、NO_IO、SEND、clear 编解码和既有 9 个读取。新 S3 原生用例在 Darwin 独立通过。 |

S3 新用例实际 1/1，0.77s。日志 SHA-256 33b6a12a569e0e17b8d0a948950dd706b0115a2c40752214cd6daec19da59be6，XML da770b5c649d50c4b1bc4e88994bbfcbd9a79f7e285d9e29023baff24be12e1b，原始原生复算记录 9eb27e2b046e4842bcf64fcb29f79d552c598d923ac41c1ddc95941b30205940。显式 Python 路径的 Pyright 零错误、警告及提示，Ruff 与 Git diff 检查通过。独立验收统一使用合成数据。

## 安装包和原权威复验

两个从接受的提交独立构建并安装的 wheel 字节相同，SHA-256 d87234a50436cc885e327d173fa283fc4ef2b263e5608397c977b2c01ef11c75。实际十叶 D10 23b54ddd73baa62e941f6e31eeee5e89851764c8a3d04456a3b3a38f22678e63，与 S1 逐叶比较仅第 5 叶改变。每个安装根均重测十叶、十项单叶变异拒绝及平台单元 golden。九份实际安装源码与所接收的 Git blobs 相同。静态实测记录 f8d5f75676de94a52b2f7c25d8a7ef402e4c62cffc2bcb726ef15de57f042916，实际安装源码读回 5e7faae562ad10efd934040b92a0a2246302b1dbe3f4d6fea57b043bea590c68，两包 43 个 Requires-Dist 的元数据复验 78acb1311a0ee1dd6f98ab070c315c33b297765cd8d8faec8435a1fc830544e5。

第一轮隔离启动停在 owner 入口之前。测试使用 --no-deps 安装候选且以 -I -S -B 启动，漏传既有第三方 typing_extensions 路径。两份失败日志 SHA-256 93d26078320f354fdf6666016c94b57cf783204a5682973e49ded4826db7680b、918b4e8acd47b4cac79e8c433b52ce1b752c2d36924e98fbc88bc9fc0ce7c285 已保留。V2 保留原隔离参数并仅附加真实第三方目录，绕过 .pth 和 editable hooks；检查实载的 142 个 dayu 模块来源全部在相应实际安装根。两个根各通过 2 项，均执行原真实 FD 子进程。OPEN 各查证 13 条原回执、五类查找、持久 token ID 和两个失效迭代器，SQLite 十表及主库、WAL、原封档和锁实际稳定。两根也通过真实首段 PREPARE 持久提交后的独立冷读 BUSY。根1 OPEN/ROTATING 证据 d9bda1e4e340af7e581049feff784395801df358de3c49f2455e6e43a5ff117b、68ad4ca6e9ded1678d8aec22c307d6726900a924338678a6baa1b3885126dc3c；根2 证据 72f971c8b22bf201d06e23660356136ee9896ef850619d5f1673041a13e59bc3、8f9e4c37fa9fbe868df4e3b173532358cc39ff21ba3627440476617687fe7355。总控综合证据 SHA-256 1863006a5ec343b875d0ee93e400aef1148cbc478bd9248c3142ad070fef9646。全依赖清洁部署属于后续装配验收。

以两次独立 nofollow FD 核实权威封存 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13 的五件实际文件 SHA 与完整 stat，主设计仍为 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a。原 SQL 资产清单 SHA-256 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673；逐个读回 90 个原实物与各自摘要相等，根划分 repo 77、package 12、archive 1。实际复验记录 s3-original-source-asset-readback.json SHA-256 31d8b8240973d3b1b6477dbc3aebb085fbd16f210648d25ff3549b07afd6a5fe。Git 生产文件 diff 为空。

当前编译注册维持 9 条。其他 6 条仍待实现其正常读入口，合成后续 PREPARE/FINALIZE 记录只证明读取关口，真实写入和运行接线须由相应工作单验收。S/H/M、运行准入、业务 PG 路径与生产签名信任不在本验收范围。
