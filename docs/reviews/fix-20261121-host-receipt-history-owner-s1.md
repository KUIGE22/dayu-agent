# Host Store V3 回执历史 S1 修复记录

本次只处理独立代码审查的 M1/M2/M3 和两个 Pyright 注解问题。独立报告 SHA-256 fd2e6637c115ada80513bfa7798b6bc15b0042d4dff4e51f3cee710e2fbfcb69，原高/中/低为 0/3/0。首轮实施原字节 SHA-256 031a31fe8f2a02086ee1bfeb00be2ae58dbdba86a4287d828630a4233c96a470 已保留。修复关闭状态由独立复核裁定。

## 修复事实

- **M1**。实际 Popen 返回立即进入原作用域唯一 try/finally。后续原始输入输出、Queue、Thread 启动、编码和 OPEN 均在同一收尾下。先真实进程终止和 wait，随后回收已启动读线程，再关闭真实管道。读线程若实际仍活着，拒绝从父同步关闭受其所占 BufferedReader，防止锁死。对真实 Popen 后、线程前的 Queue 分配注入 MemoryError，确认返回固定资源诊断时原 returncode 已获得、两根管道已关闭、generation EX 可取得。
- **M2**。故障隔离已发布时，在原 deadline 或任何互斥等待之前统一拒绝；等待期限届满和实际获互斥后也重新判断。真实隔离子进程保有原部分消费 SQLite 语句，强回收前仍持 generation。GC 后过期和有效未来截止均得到同一 Integrity，实际外部 SIGKILL 后才释放。该状态要求原运行进程终止，由未来实际 supervisor 运行资格接线负责，无进程内重绑或重试。
- **M3**。OPEN 只核当前 Host 三件套及归档目录根。给出实际段请求后，流式目录读取只保留本次原 locator 与已认证必要名字，FINISH 只复核原被请求集合。真实目录加入 96 个不相关、规范形状的名字，实际目标可经生产 worker 读取并重核，名称缓存只有该目标的 final 和 lock。原同名 inode、case-only 名字、pending 与期限失配继续拒绝。
- 父管道函数类型通过 IO[bytes] 匹配原生 Popen.stdout，合成 SQLite opening 负例的 isolation_level 类型对准实际 None。控制帧、字节上限、deadline 及原 SQL 未改。实际争用只有在父截止前收到对应的真实子回复时才分类为 LOCK_CONTENDED。同一绝对截止届满且没有及时收据时给 DEADLINE。两者继续映射既有私有 BUSY，不接受迟到证据。

## 当前候选身份

| 路径 | SHA-256 |
| --- | --- |
| dayu/host/host_store_v3_quiescence.py | 72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4 |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 54ddbe8a36af46015d477b084b5bed57796a68d88eec90edcb0d9666f8955f97 |
| dayu/packaging/host_store_v3/_receipt_history_files.py | 6c8881a547b0ce837abf2d448a49dca4e076555bb38e9c6a9251353b932fe129 |
| dayu/packaging/host_store_v3/_receipt_history_fd_worker.py | 49d649c0f14f54c00a7633797b67f3cb24a866ebfc50471ad07e90930795f0b6 |
| tests/application/test_host_store_v3_receipt_history_owner.py | 33d0e0521807b34aad9977d91c2e93de92af2d212b26fa424c9397447bbad01d |
| tests/README.md | 8da35325c7ef624e1a8eba7a224932539cb37348d46921d9b5a98e598742970c |

worker SHA 固定在 handler 的实测代码与固定启动字面量。依据实际十叶原测量程序，原 source D10 c7f96ba683d55a57f035de8d60f0c809aa3fb97bc2de0e24ae9a2eac6c45496d，当前 source 候选 D10 3906598f19dad83787274ba1a5a3bae1eb20e4414aa86f13e39bc061ffbf006a。只有第5叶改动，其余九叶与 Git 原内容逐字一致。实物 wheel 校验仍以实际独立安装证据为准。

## 当前实际验证

- Darwin CPython 3.11.15 / SQLite 3.50.4，27 个当前原生定向用例通过（3.66s）。用独立 PID 持有 WAL，验证当前读根的真实 main 与 SHM 锁、以及原 mutex 和 generation。F_GETLK 第三进程给出聚合 main 和实际 reader PID 的逐 SHM read mark，另由 keeper 发起忽略自己 main 锁的检查分辨本次 RO。没有使用单个 F_GETLK 枚举全部重叠锁。
- 当前 Darwin 受影响回归 **1307 项通过，0 失败、0 错误、0 skip，295.06s**。日志及 XML 见 native.47gv_nrx，证据哈希 **`s1-darwin-fix-affected.log` be9930e0e1f0e53d445419883da4a06d8b05d16a6c80c588506bfa6d4e34ff78，`s1-darwin-fix-affected.xml` 5805138b3a085fb49c294b98bca9a86953268b5cabc0e69e51f399a0c4107d06**。
- 当前 Linux arm64 来自现有默认 Colima 的本地已核镜像 57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de。只读挂载当前候选工作树并在容器内核五个实际 SHA-256，最小 wheel 在一次性容器 venv 受原 constraints 约束安装、未更改宿主全局依赖。独占容器 3bca68bbb808，**实际 UID 1000、CPython 3.12、SQLite 3.46.1，27 项通过（3.51s），实际进程退出 0**。终端中完整 pkg versions 以及 UID/SQLite 源，日志 SHA-256 **0c973b488b6d11ddf4b86831bfec2df3349f9fe5aacdb06e616e08b1b0267388**。完成后实际查询无本任务残留容器。
- 实测当前新行为分域覆盖。handler 新增/修改语句 173/213（81.22%），quiescence 新增/修改语句 11/11。新父模块 254/278（91%），采用独立探针直接运行子进程 FD/管道 coverage 探针实际执行 271/298（91%）。worker 优先保持生产 -I -S -B 实际固定入口，故 coverage 仅作为同源独立测量。直接 27 项覆盖记录 JSON SHA-256 ace970968be6e167c93a8531c7ad48b38570164da65bff95a36cd744088fb09a，worker 独立实跑记录 36eac1ab668b136d16e10c591162c5d0a932ea24122a54d278638407ba315740。原整个 handler 与 quiescence 的覆盖值由实际扩大回归数据报告为 **handler 1557/2773（56.15%），quiescence 1019/1662（61.31%），`s1-fix-parent-lines.json` 6d5b028c040bfac32014b3a4db416f4b6b01815af82f15af6ef3979d126bd2db**。
- 显式 Pyright 零 errors/warnings/informations，Ruff 及 git diff --check 通过。原五个现场封存实物完整 stat 及 SHA-256 与 501a 原记录一致。SQL、原回执编解码、原 schema/围栏、registry、O44→Q15CAS 实际路径与原90清单未修改，清单 SHA-256 90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673。

S1 实际交付为私有真实 SQLite/FD 物理快照。S2 的全 LIVE/SEALED、实际 BEGIN 和原 W19/索引聚合校验未进入此切片。既有 compiled reads 仍为 9，剩 6 条读取体，运行权限无新增。真实 broker WAL keeper 的实际生命周期、启用前已知旧 first-SEND、ADMIN 与 legacy raw SQLite-family FD 的安全收尾、实际装配与后续全链拥有者仍需各自验收。现有 NO_IO 内核借用 SQLite 连接。
