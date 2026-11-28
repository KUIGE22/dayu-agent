# Host Store V3 共享回执历史 S1 独立代码审查

**待修复。开放高／中／低 0／3／0。** 受审范围为 S1 实际私有物理 snapshot 和归档读取所需 FD/IPC 边界。隔离基线 `e0dabe34b0f99c6037c63d597266855a4789d82c`，tree `4655e3c6ce62f235eaf0c5110e7f9ea78f5641c1`。已接受 R2 `c4423ac04788e58d947740ffcb610abaa4d562a45a4516da65b22b38eed40299`。对 501a 原封存的主设计、两份原日志、候选和备份逐一用独立 no-follow FD 双读原 stat 与完整 SHA，当前主设计 `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。

| 候选 | SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_quiescence.py` | `72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `1f94fbc04a33f7ad7b8ac75671b4de87414dbfdce80efd9e519eeca9edfb274a` |
| `dayu/packaging/host_store_v3/_receipt_history_files.py` | `e173147cd7600f1d00bf9ca8667b8a8b9e32b3db829a2cedc61eb8757651375e` |
| `dayu/packaging/host_store_v3/_receipt_history_fd_worker.py` | `4de42b8eb10c51280231467c36044e84349f50a0a2ad05262be440351d26a91c` |
| `tests/application/test_host_store_v3_receipt_history_owner.py` | `509a76bb1c27418f7ac5efde52545267f959ebe9775c279baf457bf2bdf160c0` |

## M1 开放，中，真实 Popen 尚未有完整 owner 时，资源异常漏掉回收

在 _hold_receipt_history_inspector_v1 内，原受控 Popen 返回后，需成功分配两个 Queue、创建 Thread、启动线程和登记回调之后才登记 _stop_process。发生在此前的 MemoryError 会返回资源失败，可是在 ExitStack 展开时仅关闭 stdin 等已登记资源。实际 child 的 stdout 未进入关闭路径，child 未由本次作用域明确等待或回收。独立故障注入保留真 Popen，并在第一次 Queue 分配抛出 MemoryError。作用域已抛原 _HostStoreReceiptHistoryResourceError 时，实际 Popen 的 returncode 仍为 None，stdin 已关，stdout 未关。独立探针在测量后明确回收该进程及 FD。 [原启动及登记次序](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/_receipt_history_files.py:503)

实际子进程一取得便进入具有独占收尾职责的结构。正常和各失败点统一按 kill/reap、已启动 reader 的 join、stdout close 的次序分别释放，且保持失败诊断。加入真实 Popen 后、Thread 前的资源异常用例，确认报错前真实进程已回收且 pipes 已关闭。

## M2 开放，中，已隔离的 broker 进程会因旧截止返回可重试 BUSY

_reserve_receipt_history_v1 先取 deadline 和等待互斥量，直到成功持有锁才看 _HISTORY_POISONED。具备有效类型但已过去的绝对截止在该判断前抛 BUSY/DEADLINE，违背故障隔离与重试的闭合边界。独立扩展原本机实际隔离子用例，让真实未关闭 SELECT 的物理根进入隔离并完成 GC 后，发送一个已过期截止的合法请求。当时仍保留 generation，实际得到 `poison-wrong-diagnostic:DEADLINE`。原测试正常未来截止分支可拒绝该调用。 [原互斥和诊断次序](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:7365)

已经隔离时，在期限或等待计算前统一以固定 Integrity 拒绝。保留实际 acquire 后的再次检查；如果等待期间发布 poison，则在准备返回超期／竞用前也观察同一真实状态。测试包含已超期和正常预算的实际故障进程重新进入。已有真正 BUSY、正常重入拒绝和每进程一条快照路径继续按现有语义。

## M3 开放，中，归档目录保留无关的合法形状名字

R2 第 38 行要求扫描仅保留预期项。子进程 _Scope.check(scan=True) 在 OPEN 已调用 archive_names(force=True)，此时没有 SQLite 选出的 checkpoint 或任何请求过的段。_scan 仍将全部符合通用 regex 的 final/锁名装入集合，FINISH 重复这一步。正确形状但与当前读取无关的历史或多余文件均可增长 S1 的结果缓存。此处的问题是保留无来源关联的名字，不是有期限的实际目录枚举。 [原名字集合](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/_receipt_history_fd_worker.py:327) · [原 OPEN 与 FINISH](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/_receipt_history_fd_worker.py:533)

OPEN 验 Host 目录三件套与实际归档根。首次实际 READ 按选中的段号／digest 构造原要求名字，流式扫描只保留这个目标和先前已 pin 的必要集合。FINISH 对实际已 pin 集合重复核验。保留 case-only alias、实际 pending 命中保全和段元数据重核。加入实际目录含无关 canonical-looking 文件的用例，证明真正合法 locator 可读取并重核，且缓存只容纳该目标。范围限 S1 的物理段。

## 已通过的独立核查与范围

- 现有 _hold_maintenance_scope 仍经同一 helper 走实际 raw leaf 的原行为。新 S1 父调用明确使用目录/stat-only scope、原真实 SH generation 和原唯一 SQLite 连接，未沿旧 resolve／SEND 路径开关 SQLite-family 辅助 FD。父只随真实子继承 Host 目录和已 pin worker code FD，受控解释器实际执行 handler leaf5 固定 bootstrap，子重新哈希所持代码字节后才运行。子独自持有原始 SQLite-family、归档和段锁 FD，使用无 SQL 的 stdlib worker 和 FD ACL。
- 主 IPC reader 是唯一 BufferedReader 消费者，完整读取控制头、精确不可变 n 字节和同序 READ_DONE。FINISH 还观察 EOF 和真实退出状态。主线程只监督单请求、通知和期限。子错误映射不回显文件路径。真实争用的原因只在截止前收到相应已认证回复时可细分，父无及时回复用原 DEADLINE。
- 独立 Darwin 原始候选 selector **23 通过，3.44 秒**。原真实 native 用例覆盖同 PID RW/RO 锁在 inspector 正常退出／被杀的保留，另一 PID keeper 与未耗尽 SQL 游标／迭代者、真实 read root 先关闭且 generation 仍持有、未证 teardown 的进程本地强隔离直到 SIGKILL。独立合成控制脚本 `eb48eb46c75679c97610a743cc70b37a597fcd2f79563f3bfa29fb2104fa3f5a`，收据 `9ac7da2dc866dc893c2dc2687d88fa5246039c2dd6d5228b6adad9c3a5959e1b`。额外核对 read-specific SHM、keepalive owner 读取相对 main、第三 PID 聚合锁和 generation。不存在一个 F_GETLK 观察者枚举所有重叠锁的证据。
- Darwin 初版扩大回归 1303 通过，用时 226.10 秒。Linux 初版新子集由实施者观察，最终证据随修复候选重新明确。此文件给出的是首轮代码验收，现有 9 个 compiled reads 和业务资格继续基于原证据，后续 S2 的历史 proof／index 和正式 broker 入口仍独立跟踪。D10 应按真正新 leaf5 测量，D10 外实际模块各自绑定实物。原 archive serializer、原 schema、围栏实现和 economic SQL 未列入 S1 候选变更。

独立审查落盘 2026-11-21 22:52:13 +0800。
