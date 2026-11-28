# F1a 私有 CUTOVER 首帧 R2 独立计划审查

结论 **HOLD，H/M/L = 0/2/0**。复核 R1 `44ea9aabfe93a7ef98119f4f96f1fedf2625835b5557326770dd5291746ac3a9`、R2 `b8dc9d9a551575c585da68eb3f5a955e6cb04c7b77b7c4a5cecbe32a6c296c9d`，以及干净隔离树 `6c422e8288989afbfb2d799b854a67122be1c363`、tree `30b7e82f89b38ffee1a7690cf22fdfe6fa301f47`。证据均来自同一隔离工作树、合成本地进程和现有 Linux VM。

- R1 M1–M4 已关闭。115B FIRST 由父端用同一个直接子 PID 的两轮 F0 START 和内核凭据核验，排除子自报 START。先预排 54B CHALLENGE，再设置 SO_PASSCRED，保持原匿名端点。以 READABLE→F0 pre→唯一一次接收→F0 post 避免依赖 SIGSTOP 或新增就绪帧。实际三条 stdio 都对照独立的同一 `/dev/null` vnode，并证明继承描述符全集。原生合成验证复用了原守卫和 F0 读法，实际已安装 #7 是待验收的新工作。 [原生预排、直接亲缘和 F0 证据](cutover-prequeued-f0-independent.json) [SCM_RIGHTS 原生截断与收回证据](cutover-native-rights-budget-independent.json)
- **M5**。R2 §单一实际入口承诺子端只接受父 EOF。原生 Linux SEQPACKET 允许仍打开的父端发零长记录，`recvmsg` 的空 payload、空 ancillary、flags 0、匿名地址与真关闭相同。实测活对端 poll 为 POLLIN，关闭为 POLLIN|POLLHUP。成功需要观察同一端点实际 HUP，并对紧随一次 recvmsg 的数据、控制、flags 和地址作严格拒绝检查。用真实活零长对照真实 close，两个分支均应到达实际已安装 #7 的 post-FIRST 阶段。 [原生区分证据](cutover-native-empty-or-eof-independent.json)
- **M6**。R2 指定 #7 在守卫后导入 #3。精确已验收模块经过 `dayu.host.__init__` 触发 urllib3 IPv6 探测尝试 `socket.bind`，而导入仍可成功返回。该副作用违反设计 L1336，进程隔离与先核 FD 均无法消除导入副作用。两端应复用单个无副作用、仅依赖 stdlib 的中立 codec，同时保留实际已安装 #7 的隔离直接执行。用独立 Python audit 记录包括库内部捕获的尝试，并用真实父子原生行为确认 direct #7。 [精确 #3 无执行绑定审计](cutover-contract-import-audit-independent.json) [设计 L1336](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1336>)

复核对象为计划 R2。R3 的关闭证据另存。
