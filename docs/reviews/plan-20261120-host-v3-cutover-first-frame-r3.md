# HostStore V3 私有 CUTOVER 首帧 R3

本补充与 [R1](plan-20261120-host-v3-cutover-first-frame.md) `44ea9aabfe93a7ef98119f4f96f1fedf2625835b5557326770dd5291746ac3a9` 和 [R2](plan-20261120-host-v3-cutover-first-frame-r2.md) `b8dc9d9a551575c585da68eb3f5a955e6cb04c7b77b7c4a5cecbe32a6c296c9d` 合读，仅替换 R2 的 child 终止判据、共享 codec 落点、相关验收写集与正式安装代的两种原生路径。观察隔离树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119` clean `6c422e8288989afbfb2d799b854a67122be1c363` / tree `30b7e82f89b38ffee1a7690cf22fdfe6fa301f47`。保留 R2 的 **54 B / 115 B** 全部字节、#7 原文件裸 SHA、父二次 START/stdio/credentials、挑战预排与匿名 socket、同一绝对期限和 owner。

## M5 子端只以真实关闭结束

精确受证 Linux 的活对端可成功排入 zero-byte SEQPACKET。实测它与对端关闭的 `recvmsg` 都返回 0 bytes、0 ancillary、flags=0 和空地址；活 zero 槽的 poll mask=1（POLLIN），关闭为17（POLLIN|POLLHUP）。 [独立原生复现，SHA d19c056e28f48b74375463bb73fae3a1faaad40344df81781917d5c9068338f6](cutover-native-empty-or-eof-independent.json)

#7 发完 FIRST 后沿 R2 同一 child deadline 对该原 FD 做 poll。只有在一次实际就绪含 **POLLHUP**、无 ERR/NVAL，且随后一次带 MSG_DONTWAIT 和 MSG_CMSG_CLOEXEC 的 `recvmsg` 返回空 payload、空 ancillary、flags 为 0 或已观测的 MSG_CMSG_CLOEXEC 反映位 和匿名地址时退出0。没有 HUP 的 POLLIN 即使 native recvmsg 给出同样的零值也拒；HUP 排队仍含非零数据、controller 异常、截断或 ancillary 亦拒，按 R2 归责关闭本次收到的全部 SCM_RIGHTS，再关闭原端点。无新 READY/ACK/no-op frame、无只靠空字节成功、无新尝试。原 HUP 后空包关闭存在的竞态只表示 peer 已真实死亡，不授权任何额外业务。单独测试真实主进程发送零字节后保持对端打开直至 child 拒绝退出，以及真实主进程物理关闭后实际 child exit0。两例都到达实际 #7 post-FIRST 分支并核对原 FD 清理。seqpacket 的传输失败/超时/取消继续原固定失败分类。

## M6 共享 wire 与真实安装入口

原 #3 源 SHA `cb376a56f9e1c1a6877a21dd77010193cc61b5f0069327fcc055a7dbb9e44f4c` 可在独立 Python 导入，但 `dayu.host.__init__` 会拉起业务依赖，已由原审计实测 `urllib3.connection._has_ipv6` 尝试 `socket.bind` 并自行捕获。不能因 import 返回就认为 #7 未尝试绑定。 [确切 #3 审计，SHA a323ad2094da7ab993acdd0c4d628108cbe994e6cd64a1ebc48ff3287d2e4222](cutover-contract-import-audit-independent.json)

把 R2 两个固定私有帧的 typed 值与编解码**仅**放在新的 stdlib-only 中立模块 `dayu/contracts/host_store_v3_cutover_first_frame.py`。保持 #3 完全原样。原 `dayu/__init__.py` SHA `c7d926aba7d9afb8cf77a3e1d5fb44d698eefce9c7061f7055ae610e1bf9d53c`，原 `dayu/contracts/__init__.py` SHA `7840db2842fb78e559798f82e386c88f455769b3cc8fbbccb106c471245483eb`，两者均原样，无 re-export、业务包 import、网络/文件/SQLite I/O 或运行状态。它是正常 wheel 的 common contract，原 setuptools `include = ["dayu*"]` 已包括，`pyproject.toml` 原 SHA `c1ad990d8d12793d2a58a3f271ddcf936b6ceedeec847c38e0237a91b82c3fe3` 不改。静态十叶清单不动，新增模块随实际 wheel 文件和完整 installation tree/RECORD 验证，不冒充第11个叶。#5 和 #7 调同唯一 codec，#7 仍必须先完成原 inherited-FD 读回及恢复 CLOEXEC，才 import。双方均不用伪 namespace、`sys.path` 注射、runpy 替身、checkout fallback、双份 codec 或 `-S` 掩盖实际 site。#7 不 import `dayu.host`、`dayu.cli`、数据库及 worker modules。R2 直接 `python -I -B <actual-installed-absolute-#7> --inherited-bootstrap-fd=<n>` 的 venv、cwd、raw digest 和单个真实 parent/child 生命周期保持。

正向先核独立 wheel ZIP/installed RECORD 的精确新模块与 #7，再实际 direct #7 安装文件走原第一帧和真实 peer closure。确认上层仓库的模块不出现在 child 的导入足迹。另用同一已安装 venv 的独立无路径注射 audit 进程核新 codec 的 import：禁止对 `socket.bind/connect`、`sqlite3.connect`（含内存）、`subprocess.Popen`/派生进程的任何尝试，含库内自行捕获。实际 direct-script native 正例再由外部对**真正 parent** 做被动 follow-fork syscall 观察，沿 `Popen` PID 只检查本次 #7；无 child new/bind/connect、SQLite 文件/数据或 worker/subprocess，允许已继承 socket 上协议 I/O、已冻结 wheel/stdlib 文件及 Linux FD 读取等必要访问。禁止以 tracer 替换 parent 直接启动的 #7。Python import audit 及旁路 native 行为观察必须各自报告，前者不是子进程启动替身。原实际 wheel P0 console 继续返回 NOT_ACTIVATED；实际 Linux #7 只作合成传输验收。 [原 child 不可绑/开资源](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1336>)

## 真正已安装父进程的前置

将 R2 要求已验 release 毫无条件地对 runtime UID 不可写的句子替换为原 L4811 的两条等价准入路径。实际 approved F0_DEPLOYMENT 安装和 readback 必须采用 `-B`，并证明 **完整已完成 tree 不可写，或通过运行后的全树 byte-equal walk 且 pycache/write 负证**。两条路径同样需要基于实际受证的安装 root 与代、真实 interpreter/venv、正式 ten-leaf framed registry 和实际 #7 time-of-use 的 regular inode/完整原字节 readback，保留从原父 hold 到同一 exact direct exec 的身份。第二路径的 run-after walk 与 no-write/pycache witnesses 归正式 installer/runtime，不从未验证的 child 报告或单次文件重读推断。#4 framed leaf 和 FIRST 原文件 raw SHA 仍由实际已核 proof 同一字节分别派生并各自比较，不从 wheel SHA 替换。两路均不接受无法验证的路径/代漂移，证据不足保持 NO_ACTIVATION。 [原 F0D-RR6-A-H3](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:4811>)

写集为 R2 原 #5、#7、`dayu/process_liveness.py`、四个已指名测试、两个 README，去除原 #3，增加唯一新文件 `dayu/contracts/host_store_v3_cutover_first_frame.py`。其余 R2 验收继续。独立 plan/code 仔细对照 M5/M6，开放 H/M/L 必须 0/0/0 后进入实现。无 source、git、依赖、服务或数据库变更来自本补充。
