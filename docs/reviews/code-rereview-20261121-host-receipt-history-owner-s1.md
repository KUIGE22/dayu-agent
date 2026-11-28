# Host Store V3 共享回执历史 S1 修复后独立复核

**PASS。开放高／中／低 0／0／0。** 基线 `e0dabe34b0f99c6037c63d597266855a4789d82c`，tree `4655e3c6ce62f235eaf0c5110e7f9ea78f5641c1`。原五个物理封存对象以新 no-follow FD 双读并复核全部 stat 和 SHA，主规范原 SHA `6feb0ec20c47b81efcec0be27bfb3831bf6ae1a7521d51fb5c3871604f9ee82a`。修复记录 SHA-256 `d224d7759b15429319d925e774c9de43e5f67360a3e13a0d7d5adb8c412f18cf`。实查修复记录中六个当前叶字节、两份 Darwin 扩大验收日志／XML 和 Linux 当前日志 SHA 全相符。

## 代码和证据

| 路径 | 当前 SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_quiescence.py` | `72ece94cf734c8d4a84a99797580913588e86af0e9eef74f73f8b393860207c4` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `54ddbe8a36af46015d477b084b5bed57796a68d88eec90edcb0d9666f8955f97` |
| `dayu/packaging/host_store_v3/_receipt_history_files.py` | `6c8881a547b0ce837abf2d448a49dca4e076555bb38e9c6a9251353b932fe129` |
| `dayu/packaging/host_store_v3/_receipt_history_fd_worker.py` | `49d649c0f14f54c00a7633797b67f3cb24a866ebfc50471ad07e90930795f0b6` |
| `tests/application/test_host_store_v3_receipt_history_owner.py` | `33d0e0521807b34aad9977d91c2e93de92af2d212b26fa424c9397447bbad01d` |
| `tests/README.md` | `8da35325c7ef624e1a8eba7a224932539cb37348d46921d9b5a98e598742970c` |

M1 **已关闭**。实际 Popen 取得后立即由唯一 try/finally 拥有。收尾先终止／回收实际子进程，再按是否已启 reader 关闭，最后关真实 stdin/stdout。独立在第一与第二 Queue 分配和 Thread 构造分别注入 MemoryError。三项均由真正的 pinned worker 启动，返回资源诊断前操作系统已经回收子进程，向原 PID 的 waitpid 给出 ECHILD，两根 pipes 均闭合。正常唯一 BufferedReader 的头、原始 n 字节、footer 和 EOF 顺序保留。 [原生子启动／收尾](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/_receipt_history_files.py:501)

M2 **已关闭**。真实 poison 在第一次计算 deadline 前、等待期限届满后以及实际获取 reservation 后均检查。原本机真实隔离子具有未完成 SQLite SELECT，在 GC 后仍由第三 PID 观察至实际 SIGKILL。独立扩展同一原生故障用例，在同 PID 另一个线程各试已过期和未来期限，均得到固定 Integrity。原 hold scope 下其他线程的正常竞争与同线程重入维持既定错误和期限。 [实际 process reservation](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/runtime_broker_handlers.py:7365)

M3 **已关闭**。OPEN 只固定 Host 三件套和原 archive 目录。归档子项按显式段请求和既有 pin 的精确 basename 扫描并缓存，退出只复核实取的范围。独立在实际合成目录加入 780 个无关 canonical-looking 文件，确认 OPEN 缓存空、明确请求后的缓存只有对应两名。另用实际 exec worker 读取多块原字节并在同 scope 重核，首次打开异大小写 final 拒绝，实际 pending 别名被识别并保留。 [实际预期集合和扫描](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-Host-Receipt-History-Owner-worktree-20261121/dayu/packaging/host_store_v3/_receipt_history_fd_worker.py:405)

独立 Darwin 重新运行当前 native selector，**27 通过，3.70 秒**。实施者的最终扩大回归 1307 通过、0 跳过，295.06 秒。当前 Linux 实际 UID1000、SQLite 3.46.1，27 项通过，3.51 秒。固定候选的 Pyright 零诊断，Ruff 和 Git whitespace 核验通过。实际 handler 新增／修改语句覆盖 173/213，quiescence 11/11，新父 transport 254/278。独立 worker coverage 271/298，原两个大模块全量覆盖另在修复记录说明。此处核的是本次新增切片。

原首轮审查 SHA `fd2e6637c115ada80513bfa7798b6bc15b0042d4dff4e51f3cee710e2fbfcb69` 的 0/3/0 和实施记录 SHA `031a31fe8f2a02086ee1bfeb00be2ae58dbdba86a4287d828630a4233c96a470` 保留当时的原候选与诊断。当前 M1／M2／M3 的最终关闭状态以本次精确修复复核为准。

## 实际交付边界

S1 实物为私有 SQLite 只读物理 snapshot 和闭合的本地 FD/IPC，使用登记语句终止、独立子退出及真实 generation 顺序。完整 LIVE/SEALED 历史索引、旧 writer FD 生命周期、真实 broker WAL keepalive／运行准入与剩余六条读取均保留其后续实际验收。当前源 D10 为 `3906598f19dad83787274ba1a5a3bae1eb20e4414aa86f13e39bc061ffbf006a`，实测只有第 5 叶变化，worker 文件 SHA 随 handler 字面量固定。实际安装验证由后续控制者验收。

[首轮审查](code-review-20261121-host-receipt-history-owner-s1.md) · [修复记录](fix-20261121-host-receipt-history-owner-s1.md)

独立复核落盘 2026-11-21 23:04:15 +0800。
