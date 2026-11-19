# Host V3 F1a 私有首帧独立计划审查

**HOLD，未关闭 H/M/L 0/4/0。** 审查原计划 SHA-256 `44ea9aabfe93a7ef98119f4f96f1fedf2625835b5557326770dd5291746ac3a9`，已核实际 capability 接受后的干净主树 HEAD `6c422e8288989afbfb2d799b854a67122be1c363` / tree `30b7e82f89b38ffee1a7690cf22fdfe6fa301f47`。R1 记载的早期分支尚未实现 capability，必须按原 L48 对 post-capability 的 #5 `b74920c7…` 与现有专项测试重新绑定。只进行合成本地审查，无 Git 改动。 [R1 计划](plan-20261120-host-v3-cutover-first-frame.md) [原 L1336 父子义务](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1336>)

## M1 子帧 START 字段缺实际来源

R1 FIRST 要求 child 产出 START SHA 及 raw ticks。L20 只列父端外部 `_read_linux_metadata_source`，它明确拒绝以自身 PID 为目标。当前 #7 只给 FD readback。保留字段需绑定已接受 `_read_linux_self_metadata_source`、实际就绪 child 的受限预算与原单调控制，且与父端独立视图相等，禁借用父 challenge 或 argv。另一可实现方案将 START/ticks 从 wire 移到父端独立受证的前后两轮和本地 witness。原 L1336 需要父端以 START 绑定真实直系子，子回显不构成该证据。 [现有外部观察](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:3398>) [现有子自身观察](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:3601>)

## M2 启动就绪与有限清理

R1 在发送挑战之前做首个完整 F0 observation。Popen 返回只证明 exec，缺一个可证的步骤让父区分 Python/FD guard 临时初始化与稳定持有。测试专用 SIGSTOP 可以避开竞态，但不能证明将来的无信号启动能走通。父可预排挑战，挑战入队后的真实 child 先完成原 FD guard，收到挑战后发第一包并持端点等父关闭或后续协议。父只用 POLLIN 作为队列已就绪，按原独立 Popen PID 取 pre-F0 后再 recvmsg 及 post-F0。用同一绝对 deadline、可中断的有限 poll 切片、授权范围内 exact child 的独立有限清理及回收，并明确凭据失败、HUP 或取消无成功 witness。 [原 F0 直接进程模型](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1344>) [无停顿原生实证](cutover-prequeued-f0-independent.json)

## M3 标准描述符角色没有得到校验

close_fds/pass_fds 不会按用途清理 0..2。R1 的 F0 FD 判定排除 0..2，原探针只显式设 stdin。L1336 规定 child 不持数据库、WAL、锁或 public socket，无论号码。选定实际 launch 的三个标准槽值并证明它们，足以保持仅一继承的私有端点。以三项 DEVNULL 为正例时由父独立核对 `/dev/null` 是预期字符设备和 rdev，再将受证 F0 子槽 dev/ino/type 对该 vnode 比较。原 F0 槽材料没有 st_rdev 字段。 [原 FD 行类型](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:1257>) [原生标准槽复核](cutover-prequeued-f0-independent.json)

## M4 PASSCRED 后首个发送会改变匿名端点

R1 在 spawn 前设置 SO_PASSCRED，父后来从该端发送 CHALLENGE。实际 non-root ARM64 6.8.0-117-generic 发现发送使 server kernel autobind，双方 unnamed 合取从 true 变 false。原 parent pair 的匿名复核不能在这个顺序下照搬。独立验证可在双方仍由父持有时先排入 exact 54 B CHALLENGE，再开启、读回 SO_PASSCRED，最后 spawn。这样 child 仍在原 FD guard 之后才消费已有包，任何返回包在凭据选项开启之后，双方始终 unnamed。后续 ACK outbound 的这一内核行为需其自己的帧计划约束。 [原生顺序反例](cutover-native-challenge-abi-independent.json) [原生修正顺序](cutover-prequeued-f0-independent.json)

## 原生能力与后续边界

- 修正顺序探针结果 SHA `cbca7b7150444ab025147f5ef84f49a5f68e2d18110256e0e7fea3c25f5df3b7`。真实同一受证 pair、原 #7 独立 direct-file FD guard、两轮已接受外部 F0、真实 per-message 直系子 PID 和 uid/gid、真实解释器和合成叶、三项 DEVNULL、EOF 回收及 parent FD 无泄漏。VM 诊断跳过无关 eager Host initializer，实际新 #7 的 approved direct-installed 执行与 qualified installed leaf 仍待验。需要钉真实 import/argv 安全路径，不能以包内 eager CLI/Host initializer 或 namespace shim 冒充角色。 [实证](cutover-prequeued-f0-independent.json)
- 成功 recvmsg 的 returned flags 实测 `MSG_CMSG_CLOEXEC` 0x40000000，ucred 单一 12 B。56 B 控制预算在 8 个 rights 和双截断时实际可送达两个 FD。先登记并关闭原生交付的全部完整整数，即便有截断、deadline 或 cancellation，也继续本次全部归责清理。Linux 未交付部分未进入接收 FD 表。探针 SHA `5c25a7f199ed9a4a6e4ea41acb4423b22de11c105e1e03cb32f2d95b9bd8e240`。不通过 SO_PEERCRED 的 creator PID 推断 direct child。 [控制实证](cutover-native-rights-budget-independent.json)
- 既定 Linux 支持 profile、Darwin fixed refusal、匿名连接的机械事实与后续安装/认证权保持原范围。同一真正安装 owner 的后续转换继续独立证明活 endpoint 和 child，物理比对材料不发 capability、ACK 或 SQLite 权限。 [L1332–1344](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1332>)
