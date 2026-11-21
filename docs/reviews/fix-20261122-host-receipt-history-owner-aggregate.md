# 回执历史 Aggregate 三项缺陷修复记录

基线 785f6f3987ea2eb432af64990a652cf721bdddf9 / 367c4e98574c016c4cc3694015c45e69a22e03a9。绑定正式审查 d326f654b03d8b37ce25e0096f881430c8dcc10510983d4992fb011604292bf5 的 A-M1/A-M2/A-M3，原范围批准 R1 ea5276734c3df6f97c7d8dadbb5c4c6f79b57e501b603541b923909b78fbcf6f、实施就绪复核 1f4692ecd4cbfcf6d56dfb7cfd4a69a5bbeec6f4d051b0d5cd2e8b240d533bec。首版工作树外建议与原 review 字节保留。关闭状态由独立复核判定。

| 最终改动 | SHA-256 |
| --- | --- |
| dayu/packaging/host_store_v3/_receipt_history_fd_worker.py | f059f4e24863e2314c28d1841a82b981723066f4fe7bdf42852f724dc8b5219e |
| dayu/packaging/host_store_v3/_receipt_history_files.py | b19ba3e5a1107d7aeb0f371b42958c49d0781366b3c637de8ad3664f3ac50b85 |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 8edf4e8ef4cbda303f4a1ec05514740255aa0fc91747644b26430f59213e0902 |
| tests/application/test_host_store_v3_receipt_history_owner.py | 4ab956e48f2648c7efe5712dcb5c27d5d83431ddbb782b576addb08fa624d6d2 |
| tests/README.md | c4346ce38278f9450369a43ffb784038f43fe15b2615ac0f23d3a29feaa4ff44 |

## 修复与原生对照

- **A-M1 已修复**。父端从同一真实 SQLite 快照依次取得短的 P15 物理定位，核实际 W19 的几何及根，再经闭合私有管道声明同一次有序位置。既有 4096 B 正文上限下每批最多 85 项、4080 B，原 18 B 帧头与原部分写及读取语义继续。子按完整实际 ASCII 名字绑定，缺名、计数错误、重复或不足状态均拒绝。持原 inode 的合法已声明位置可按需要选择和重复读，退出重核完整原名字和已触及原物理 pins。实际目录稳定时初次和退出各扫描一次。32、64、128 段分别观测 2×64、2×128、2×256 次目录项访问；128 项穿越额外批。实际加入一个无关目录项触发一次复验，原名字集合保持只有已绑定项。原 S2 完整顺序、P15、归档字节、pin 和 A0 校验继续负责历史成立。
- **A-M2 已修复**。父用原生 poll 等待既有两根实际父管道；整数毫秒按原不可延长绝对截止向上算，最大 OS 有符号范围后的等待仍使用原截止。体内再次核真实期限；及时的可读通知可与关闭同时到来，坏 FD/失败等待保留固定诊断。专用真实非虚拟管道的父进程维持系统合法高 FD，真实 _input/_notify 同时超过 1024。用真实可读、EOF、无效 FD、过长可等待值及原实际源/传输关闭负例覆盖。
- **A-M3 已修复**。在健康读取的实际 SQL、子 FINISH/EOF/退出、最终 scope/fence、generation 和 reservation 全部关闭后执行一次原截止。独立延迟位于真实子成功 FINISH 之后的父 scope 核验，以及真实原 generation/外层释放后的位置。两者的可发布成功均被拒绝，真实锁已释放；先发生的原 pending 错误保留，不以迟到重写。没有加入严格实时时间承诺。

## 验证

- Darwin 定向 25/25，4.92s。log SHA-256 d1dde644dc43193fd170181a74c210cdd9f768bf26be09aa8c335b60b1678f28，XML aa74a3831030cdc410679e3125843e80af2ad346aef2d4d8f251a36c1499756a。显式 Pyright 0 个错误、警告或提示，Ruff 与 git diff 检查通过。
- 同一生产源码的 Darwin 扩大集 1523/1523，308.48s；扩大集与初次 25 项定向采用当时测试 SHA 974f55045df1db57cdb47fe48b4eb7d75964e157f31fe7e6b8aabf617c206632。扩大 log SHA-256 96a523f27a8d96748a2dc09ff7205e29bf14146703259a1e90b41ca7cd166a44，XML 4d5c5b616a602779f38ff907b7424e5569cf7d4c6e8214ee24080c85479d3b2a。唯一变更用例用最终测试字节在 Darwin 定向 1/1，0.20s，log c8bb3ea6535e88bb4611c4d7de2982a25a67d44ed0f55404d011bbde37a6008b，XML cada3fb3e5a9d1ca42fa4df6b3cfd15e3abb16d2579a2464fb113130833d5e8f。
- 同一生产源码的 Linux 整组初次实跑 83 通过、1 失败、退出 1，含 S3 独立实物 oracle。唯一失败的目录变更试验未先证明原时间戳实际变化，从而实际只观测 [64,65] 两次扫描。修正版在真实新增无关文件后，以合成档目录 FD 设实际 mtime，先核所持 FD 的 ns 元数据已变化；最终 Linux 定向该项 1/1，0.56s，pytest 和外层实测均退出 0。两轮对照均用原 Linux UID 1000、SQLite 3.46.1、CPython 3.12.13 和既有 27 项锁定试验依赖；两任务实际容器 76a546eeceee 和 fc574e0c9b07 均已移除。首轮 log SHA-256 701a3464e1ed8c0a8285fa922211f91680a9509c644bac4b626bd354e1ba5653，XML 5e8eeef410dfd70f731c740e0ddb8dd427678c6fc67c472a2f085577ae8c784b。最终定向 log 248c6d7b9fdd7930faf17afa512fb9ff2f05ecf2d976fec734e4ca14957276db，XML 838b1a1edd7c9fe73393374dcf19cfcfed827330d8174dde3bc2b78b3c713669。最终测试文件只有该试验变化；两项分轮证据保留。
- 原生 scope 的父 transport 与 handler 整文件覆盖分别 286/311、2675/3085，新或改可执行行 40/42、31/32；主 coverage JSON SHA-256 2674d608d7d3f38845e5fa51a181c57fc9e145189b963f95c45ed56cfe68752e。另对同 worker 源以独立进程、真实受限匿名管道覆盖 12 项，整文件 295/322，结合原生直接目录用例的新或改可执行行 42/43。独立结果 20552449f15f15337d72b706026dd8b267f0a01cd4d89431a22198812704eb9c、覆盖 JSON 58bc38e9969afc4af52722c9dc2f9fb293d0d0f3989a3e2a8d01f38d548d90b9。实际生产固定启动测试维持原 -I -S -B。
- 从同一 785f6f3 接受的源码树分别覆盖三份同 SHA 生产文件，构建并独立安装两份相同完整 wheel，SHA-256 d2ffd9862e13f2584b75ee33a6fbd3e50eeb90ef3ac81ca87e59a29003616dd4。源覆盖清单 SHA-256 7901ae6b8ac29c9dc97850c58218cfce0df5678bc26d19213ce703d90ca55855，实际安装十叶与源同一 D10，静态收据 2e212750710226071905ae1343f5d2d6c3289b37ad4d68c3d304d87c68b90be6。九份安装源码的实物读回 850ef4c2697885d3174b6e5df97e3fdb28eef62a5ed113cf0e44b1317605acf2。43 项 Requires-Dist 的原元数据 SHA-256 3cba21316a837486d8104cedc3350c7290d94f8f446d4dc6bba58560353517b4，两根读回 420499ee7d3ffc8c68cca4bc24fec5c90fb16df9c227c4b40b153e105b50a87b。两个实际安装根分别通过 4 条原生用例，各 7.23s，log 均为 6cb885c470cdeb96abf10fb7c384213da7eba10e23e2ca2a13c1b857a9e970eb。每个 fresh 进程均观测加载的 142 项 dayu 模块路径来自该安装根；正常及 high-FD OPEN 各核 13 条回执与五种查找，两端实际 FD 为 1219/1220，worker 退出 0，清理后可重开。两根真实 FINISH/EOF/子退出 0 均发生于截止前约 2963 ms，原父 scope 核验发生于截止后约 35 ms，最终 generation 核验发生于截止后约 36 ms。两根均拒绝发布结果，返回 DEADLINE，独立进程取得独占 generation 后健康重开。健康首段 PREPARE 的原生冷读取 ROTATING。SQLite 十表、原主库、WAL、档和锁实物稳定，SHM 另行观测。本次是现有 QA 第三方路径下的安装组件验证。

| 实际安装用例 | 根 1 JSON SHA-256 | 根 2 JSON SHA-256 |
| --- | --- | --- |
| OPEN 五类查找 | 023b6ec99d50586e5e5e2379cbb583c300e6d002259f0c1444f4e66033a41bd9 | 93d3eb8847b5e4c7f0ddb934ed512ab5b8827a7fcd38850707fd3c689ad5b918 |
| High FD OPEN | c71b922d8a643fff60a3184eb3bc5609df997080e19a12e25dc63e7e1aa8ba34 | f0799d4f9884e13c79382b2bba20228eb3e968f49b70d1fe72e644d03e12585f |
| FINISH 后晚退出 | e0100e53ab3281691c63d05b720a0cf14a6a97adc0dfd0abc572267ef0c64c2d | 49d9400dfcc50e4d707ef19d778aa574851c57b486346c4df21d2bb7594d2020 |
| 原首段 PREPARE 冷读 | abfdb20ce198698bf556fa74b03b70888550b14fa9bf47e99b6846290f97a0ec | ae40abf9d0e9091bdae2029154260b645a83b26dce31f14a60b59218af63c3f4 |

验收用仓库既有 Python 执行 `python -m pytest -q tests/application/test_host_store_v3_receipt_history_owner.py -k aggregate`。最终单项在同文件选择 `::test_host_store_v3_receipt_history_snapshot_aggregate_directory_scans[32-True]`。Linux 两次按只读装配脚本 start.sh 6bdd4f9efa625b1e0c112180d64520416e49c860488db90978b458c1d950df15、整组 execute.sh 63f61a8356b660f8cb9a9ed9af509d0f434d65a7130c2c74252605d70848111f、单项 execute.sh 8ae0de9452014c6f1d568e0df7f83eedd4b999e405c6dbdf07e0f37a2c74e675 运行。其中整组包含两个回执历史测试文件，单项仅选择上述变更的目录测试，两次脚本明示实际 pytest 退出状态并保存原 XML。

原 handler 中的固定 worker SHA 实际与新源码相同。源十叶 D10 由 23b54ddd73baa62e941f6e31eeee5e89851764c8a3d04456a3b3a38f22678e63 变为 2a6aad4917baaac4e05bc8248bf682c8467b4b79660ed4f7e2a4b1ad5797d9d3，仅第 5 叶改变。Git 原 quiescence、协议 A0/归档编解码、schema/fence、操作契约和后端 SQL 路径均未改。已从独立 nofollow FD 两次核原封存五件实物的完整 stat/SHA，实际逐个核原 manifest 90 个文件，实测 SHA-256 c777d243fafcbfbce16f88537fbc3390f28584fa2e9d4926e5986c4343eb0250。合成数据覆盖原 SQLite 读根，当前私有读取不接入 PostgreSQL。

该修复维持原 9 个编译读取。其余六个读取由各读处理体负责接线与验收。正常运行装配及外层 S/H/M 资格由 broker 装配工作负责，后续段实际 PREPARE/FINALIZE 持久生产者由轮转写入工作负责，跨库业务链由相应 PostgreSQL 路径验收。
