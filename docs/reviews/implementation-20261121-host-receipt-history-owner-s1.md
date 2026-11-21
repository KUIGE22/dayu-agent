# Host Store V3 回执历史 S1 首轮实施记录

此记录固定首轮候选，尚未通过独立代码审查。基线 e0dabe34b0f99c6037c63d597266855a4789d82c，tree 4655e3c6ce62f235eaf0c5110e7f9ea78f5641c1，接受的 R2 计划 SHA-256 c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299。主设计完整 SHA-256 6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a，原五实物封存 501a170286097ae088d22e53275bd8ecfebdfb064be37c392b07ef6af433bc13。原样复核五项实际 no-follow FD 及完整 stat。

## 实施和初测

- 抽取原维护目录解析。S1 父持祖先目录、真实 schema generation SH 和真实 SQLite 只读连接。独立 exec 子持实际 no-follow main、WAL、SHM、归档和段锁原 FD。原共用维护调用仍打开实际数据库叶。
- 子代码文件从受核安装目录持有并以真实 SHA 绑定实测 handler。固定 -I -S -B bootstrap 经原 code FD 重哈希后 compile/exec。一个管道读取线程处理整次控制帧、同一不可变 buffer 和同序 footer，父端守原单调期限。Darwin FD-native ACL 与 Linux FD xattr 分支均实跑。
- S1 的实际 W19 和目录读通过私有登记 cursor。正常和异常路径先关闭实际扫描与 SQLite 读根，再结束子进程及原 generation。实际 SQLite 读根不能证明关闭时保留唯一进程本地 lease 并拒后续快照，由真实 OS 进程退出释放。当前未改变任何外部准入或 broker 生命周期。
- Darwin CPython3.11.15/SQLite3.50.4，原生新选择器 23 通过（3.29s），受影响 1303 通过（226.10s）。Linux Colima 本地 arm64 镜像 57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de，任务唯一容器 ae11d3e4ba8b，CPython3.12/SQLite3.46.1、UID1000、RO source bind，23 通过（3.11s），实际自动清理并确认无残存。私有虚拟环境从锁中安装最小合成所需依赖，完整终端版本在外置日志。Docker 默认环境及用户源目录未变。
- 独立直接 worker 覆盖九个真实管道及 FD 形状控制，269/296 行（91%）。正常实际受控 worker 不承接 coverage 注入。父 transport 新文件 239/272（88%），新物理段 handler 变更语句157/205（76.6%），quiescence 变更语句11/11。全量旧历史模块只跑新 selector 的覆盖不作为原代码完成证明。Ruff 通过。显式 Pyright 首轮发现父 stdout IO 类型注解与测试 isolation_level 注解两处错误，见下一轮修复。

| 路径 | 首轮实际 SHA-256 |
| --- | --- |
| dayu/host/host_store_v3_quiescence.py | 72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4 |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 1f94fbc04a33f7ad7b8ac75671b4de87414dbfdce80efd9e519eeca9edfb274a |
| dayu/packaging/host_store_v3/_receipt_history_files.py | e173147cd7600f1d00bf9ca8667b8a8b9e32b3db829a2cedc61eb8757651375e |
| dayu/packaging/host_store_v3/_receipt_history_fd_worker.py | 4de42b8eb10c51280231467c36044e84349f50a0a2ad05262be440351d26a91c |
| tests/application/test_host_store_v3_receipt_history_owner.py | 509a76bb1c27418f7ac5efde52545267f959ebe9775c279baf457bf2bdf160c0 |
| tests/README.md | 8da35325c7ef624e1a8eba7a224932539cb37348d46921d9b5a98e598742970c |

外置原生证据目录 host-receipt-history-native.47gv_nrx。首轮 Darwin XML SHA-256 3733a5e1cf8cb23e9509a53c7c3415893ba630569a3183a5ce84cb7f1a9eb4fe，Linux 日志 ae41ac5d743d03cb96951660a1e03acec72b84d50de4a32f87add115769965da，worker 执行收据 4b21459bf7ce2c31eb598c459535d6641e5fb0f8c6c585364c382116af81b939。

## 首轮审查仍开放

独立报告 fd2e6637c115ada80513bfa7798b6bc15b0042d4dff4e51f3cee710e2fbfcb69 的高/中/低为 0/3/0。M1 为真实 Popen 后、登记前资源异常的回收缺口。M2 为致命隔离与过期诊断顺序。M3 为保留归档目录中无关规范形状文件名。首轮测试及覆盖率仅绑定表中候选，修复后须重新核对实物。

原 90 项安装清单 SHA-256 为 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673。原回执编解码、schema、generation、实际 registries 与 O44→Q15CAS 保留原字节。本阶段交付限私有实际物理快照，完整历史查找、运行准入和 6 条新增读取体尚待各自验收。
