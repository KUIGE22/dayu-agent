# HostStore V3 私有 CUTOVER 首帧

观察主树 /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119，clean HEAD 39ed6ab544234e52a0c8d32722641946f432003d，tree e99b7e28ea3a303234daf0d557f25b4a0b0ad145。原设计 SHA‑256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81。本稿选择第一个实质性坏形状拒绝和正向原生验证单元，待独审，不代表真实运行时准入。ordinal1 capability 实施独立。 [首帧](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1336>) [崩溃门](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1344>)

| 冻结源 | SHA‑256 |
| --- | --- |
| dayu/host/host_store_v3_operation_contracts.py | cb376a56f9e1c1a6877a21dd77010193cc61b5f0069327fcc055a7dbb9e44f4c |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 77867509002de38712aa611310ffc55877e60b0d41b35ef3f5b4492e505f1b00 |
| dayu/cli/workspace_migrations/host_store_v3_cutover_client.py | ab30232732b272da3f3ffc767942f610ab75c37b862e2663d24c7cbf5f196c04 |
| dayu/process_liveness.py | b4f6c472b8b9f4418734098af44ea32b86807720c5adcb74676c90c183af8caf |
| tests/packaging/test_host_store_v3_cutover_bootstrap.py | 29e16f948a89c1172619831711554adfa652cd1b5cc39f10ee0bc3c38a69b743 |
| tests/cli/workspace_migrations/test_host_store_v3_cutover_client.py | fb1fac3da4adbd37eb592a935bdc8b105252b368cffff9ed98edfe9023f5e331 |

原父 helper 在 Linux ARM64 原子创建匿名 SEQPACKET，两端验证 CLOEXEC；原子 helper 核唯一继承、真实 AF_UNIX/SO_TYPE/stat 并恢复入口 CLOEXEC。独立探针用合成子实际证明 SO_PEERCRED 报创建父，SO_PASSCRED/SCM_CREDENTIALS 报实际消息子，双截断和额外继承的失败都真实发生。该探针未调用原两个 helper，也未证明 F0 START、安装或认证。原生 result SHA b60a21a225566034afeb0c54c3f838998bc3e962e2940d47c63c094e47406a44，probe SHA 9b1b25b65957dbe11550382a9fd24b03fb1f40f92d7d6907c13e87bdb1403f80。 [父端](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/runtime_broker_handlers.py:997>) [子端](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/cli/workspace_migrations/host_store_v3_cutover_client.py:215>) [原生探针](cutover-native-peer.D6Vm1J/result.json)

## 首个实现单元

现有 #3 contracts 加有限首帧编码。现有 #5 parent leaf 实作 Linux bounded receive/compare，包括每包 kernel credentials 和现有 process_liveness F0 事实。私有 verifier 只结合当前父已经持有的同一 socket 与自身成功创建、仍独占回收的真实直系 `Popen[bytes]` 及预期 inode、leaf、执行 ID。拒绝 public 裸 PID/FD 接口、通用脚本 launcher，以及从首帧反推独立 expected 字段。返回机械比较材料，拒绝含 socket、nonce、可使用的连接 ID 或 capability。本单元无 P0 调用、SQLite、备份、marker 变更或 public bind。

合成验收可直接使用受测 original helper 和同目录固定 test leaf。测试 owner 在其专属只读观测目录冻结合成叶，原生 no-follow open + fstat + 完整 SHA 做 parent 原预期，固定绝对解释器和脚本 argv，前后复核实际同一 inode/字节。child 未从 argv/env 得到 leaf 摘要，在 original `_read_inherited_bootstrap_fd_v1` 后独立读取其实际合成叶。原 `_read_linux_metadata_source` 可验证实际解释器 ELF vnode/SHA，它不证明脚本或 wheel 的安装。正式权限前置仍要独立、真正 F0_DEPLOYMENT installed readback 与 accepted launcher 将**实际执行的叶**绑定到这个 child，并在验帧前持续持有。不得从完整 wheel SHA、argv/path 或 child 自称填补。无正式同源安装证据时只做此合成资格层，不启 ADMIN。 [原安装门](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1329>)

### 候选闭合二进制合同

两类各一条 SEQPACKET，固定 6 B 头为 ASCII `DYFC`、版本 u8=1、kind u8，所有整数 big-endian，无填充。每项类型和宽度严格，拒未定义 flags、尾随、长度不符和部分包。

| 方向 | 两条完整有序值 |
| --- | --- |
| parent→child CHALLENGE | kind=1，54 B。头6，execution ID bstr16 非零，nonce bstr32 非零。 |
| child→parent FIRST | kind=2，155 B。头6，execution ID 16 B，nonce 32 B，pid u32 正且≤i31Max，原 START SHA-256 bstr32 非零，原 `LINUX_TICKS:` 后缀的 u64 原值，精确 client leaf SHA-256 bstr32 非零，bootstrap fd u32 3..i31Max，st_dev u64，st_ino 正 u64，family u16=Linux AF_UNIX，type u16=Linux SOCK_SEQPACKET，flags u8=`0x02`（bit0 入口 CLOEXEC=0，bit1 恢复后=1，余位0）。 |

挑战 nonce 在本次原 pair 下由父 CSPRNG 只取一次 exact32，非零的事实不从随机失败重试。不能用 argv/env、子 echo 或旧 nonce 作 parent 独立预期，也不能由父将 START、leaf 或 FD 期待值放进 challenge。日志拒包含 nonce、整帧、paths 和原始 proc 内容。合成 golden 可用固定非零值，真正父实现没有传入 nonce 的外部入口。统一失败 `HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID`，含 unsupported、取消/超时、死亡/EOF、身份、包或原生失败，保留必要固定内部原因，不扩公共错误。无 stage/ACK、断线重发或连接恢复。 [原边界](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1344>)

### 原生父子证明顺序

1. 同一父创建原 pair，在 spawn 前为 server 设置并读回 `SO_PASSCRED=1`，保留两端不同的实际 fd/object、stat、family/type 与 CLOEXEC。按照原唯一 `close_fds=True, pass_fds=(child_fd,)` 直接 child，父立即关闭子端副本并复核原 server。Linux ARM64 已冻结 kernel/glibc/procfs 检查保持原样。拒绝路径由唯一 parent 关闭并回收其 child；验证期间父独占 reaping，用 `waitid(P_PID,pid,WEXITED|WNOHANG|WNOWAIT)` 不回收到期或死亡结果，避免 Popen.poll()/PID 复用或 kill(0) 猜测。现有 F0 每次观察仍需原 pidfd 和真实 procfs。
2. 在原 `_LinuxTaskControls` 下，先用 parent 原 `_read_linux_metadata_source` 对自己实际创建的 PID 取 START、原 real/effective/saved/fs UID/GID、实际父和双轮 FD facts；不可用 frame 自报 pid 选目标。测试 child 可在调用 original inherited FD guard 后自行 SIGSTOP，父针对该直接子 bounded waitid 确认稳定停顿，再发送 challenge 和 SIGCONT。此同步仅用于合成 fixture 避免启动 transient FD，并非新增线上 ready 帧或正式权限条件。正式调用需要在相同 deadline 内已观察稳定受证原 child，否则失败。观察和挑战时不得人为放宽原 F0 profile。
3. 共享一个 absolute monotonic deadline、epoch 和取消检查。用 poll + `MSG_DONTWAIT` 在同一 socket 发送一次 exact54；发生短写、异常、过期或取消即止。接收一次 `recvmsg(155, CMSG_SPACE(12)+CMSG_SPACE(4), MSG_CMSG_CLOEXEC|MSG_DONTWAIT)`。唯一控制件是 `SOL_SOCKET/SCM_CREDENTIALS`，`=iII` native endian 的 signed pid / unsigned uid、gid，严格12B。拒 `MSG_TRUNC|MSG_CTRUNC`、其它控制件、未知返回位和任何无凭据/长度不符；以独立 exact kernel probe 冻结无截断时常见返回 `MSG_CMSG_CLOEXEC` 反映位，禁止猜测 MSG_EOR。若出现 SCM_RIGHTS，先一次性归责关闭本次实际送达的所有完整 native int FD，再报告包或控制失败，即便同时有截断。调用输入必须带 MSG_CMSG_CLOEXEC；未送达的截断部分由 kernel 关闭。无其他 fd 或通道 fallback。
4. 结构、challenge 与真实 message credentials 通过后，父再次对同一真实 child 做原 F0 完整观察并要求活链接。按位一致的两份 `StrictProcessStartIdentityV1` 含 boot/start hash 和 exact ticks，核 first frame 两字段，实际 `StrictProcessParentIdentityV1`、原 task 的 PPid/Tgid、workspace owner 各份 real/effective/saved/fs credentials 不漂。SCM pid/uid/gid 对应原 Popen pid 与已核 real UID/GID。两轮 child FD 表除标准 0..2 只含原唯一 bootstrap number，真实 stat 的 dev/ino/mode 等于父保存的子端 socket；state 不允许 daemonize、另一 PID、exec 解释器变化或父变化。子帧 bits 由 accepted 子 helper 的真实 inherited/restored readback 产生，与预期 tuple 匹配。不能以父的 CLOEXEC 代替它。当前原 F0 FD facts 没有可单独引用的 child fdinfo flags；除原 child helper 的可信运行与读回，本阶段不另造 kernel 证明。另验父 retained endpoint 仍同一 socket 和 SO_PASSCRED，最后 deadline/未回收 child，返回私有 witness。产品连接状态后续仅由唯一 installed parent 本地生成，禁止升格测试 witness。 [原 START/parent/F0](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:3398>) [原 FD facts](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:1257>)
5. 一次 attempt 一个 pair、一个直系 child、一次 first-frame verifier，存同一 owner 的 lexical 生命周期。资格 test 成功后父关闭，原子接 EOF 后退出，父 wait 实际子。失败关闭父端并由同一 owner 停止和回收 exact child。后续真正 owner 必须使用同一活连接再走 capability，并拒未授权追加包、重放、第二 child、重建连接或 public endpoint。本单元不造认证缓存或 ACK 字节。

Darwin 已有原 explicit F_SETFD/F_GETFD、libproc 子 FD inventories 和实际不支持原 socket 类型时拒绝。当前 Linux 首帧资格在所有 Darwin/其它平台 fixed refusal。Darwin 能机械建立 AF_UNIX SEQPACKET 也不能从 getpeereid 的 UID 或 creator 事实推导 per-message 直系身份。只在独立 native Darwin 证据给出其真实角色、START 和安装绑定后另审。P0 仍 `NOT_ACTIVATED`。 [原 Darwin native matrix](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/packaging/test_host_store_v3_cutover_bootstrap.py:42>)

## 实施写集及实证

- 正例在 exact Linux ARM64 原 VM/nonroot profile 实际走 accepted pair 和 inherited helper、真实直系 exec、单包 ucred、F0 双观察、synthetic leaf 和独立 wire oracle。保持相同原 child 至父验证关闭；记录 no FD leak、无第二 child/live socket、零 DB/caps/public endpoint。资格 evidence 不声称 installed runtime。Darwin 测机械与本阶段 fixed refusal。
- 原生负例包括 wrong executable/leaf（改变独立叶 / 帧值各自能拒）、wrong pid/start/FD dev/ino/type/CLOEXEC、同 inode stale nonce/execution、子原 extra inherited FD、wrong per-message credentials（独立 test sender，无额外 attempt child）、真实 delivered rights 关闭、双截断、对端 EOF/死亡、absolute deadline、取消、原父端换位与 first-frame replay。定长 54/155 另走独立 stdlib golden 和所有字段换值、边界、非 canonical。
- 仅写 existing #3 `dayu/host/host_store_v3_operation_contracts.py`、#5 `dayu/packaging/host_store_v3/runtime_broker_handlers.py`、`tests/packaging/test_host_store_v3_runtime_broker_handlers.py` 和两个相关 README。#7 原 child FD 机械源与 process liveness 不改。由测试独立编码首帧、调用原 child helper；正式实际 child 发布线接入由后续 installed gate 做。若原 F0 实测无法证明现有字段，冻结证据并回独审，禁止 fallback metadata parser。
- capability 正在修改 #5 及同测试路径。先 plan 及独立 native feasibility，capability accepted 后重新 pin HEAD/tree/changed SHA 才进入不交叉的 implementation。需要独审 H/M/L=0/0/0、Ruff/Pyright、原 native data-free 环境、FD/F0/capability/原 contracts 回归与 P0 五阶段 wheel。安装与真 ADMIN caller/ACK 仍待各自证据。
