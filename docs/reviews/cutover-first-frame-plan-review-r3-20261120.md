# F1a 私有 CUTOVER 首帧 R3 独立计划审查

结论 **PASS，H/M/L = 0/0/0**。R1、R2、R3 按显式覆盖关系合读。独立校验隔离树 `6c422e8288989afbfb2d799b854a67122be1c363`、tree `30b7e82f89b38ffee1a7690cf22fdfe6fa301f47`、空 Git 工作树，以及以下三个计划字节。

| 修订 | SHA-256 |
| --- | --- |
| R1 | `44ea9aabfe93a7ef98119f4f96f1fedf2625835b5557326770dd5291746ac3a9` |
| R2 | `b8dc9d9a551575c585da68eb3f5a955e6cb04c7b77b7c4a5cecbe32a6c296c9d` |
| R3 | `2857fc4af4a6abf30f878131decc2831a19e370444af19c3c09b6bcf4881ae56` |

- **M1–M4 保持关闭。** 预排 54B CHALLENGE，再设 SO_PASSCRED，避免 Linux 发送触发 autobind。父对已知直接 Popen 子 PID 在接收 115B FIRST 前后独立各取一次原有 START、provenance、stdio 和 FD 全集。按消息核 SCM_CREDENTIALS，父 socket 保持匿名、CLOEXEC、同一 owner。单一绝对 deadline 和取消检查覆盖两轮读，收取实际到达的全部 fd，再处理截断与错误。原生试验证明匿名、直接身份顺序和全部已送达 rights 回收。 [独立预排及 F0 证据](cutover-prequeued-f0-independent.json) [rights 原生证据](cutover-native-rights-budget-independent.json)
- **M5 关闭。** R3 §M5 成功要求原端点实际 POLLHUP、无 ERR/NVAL，随后原子读取一条空数据、空控制、不截断、匿名的记录。无 HUP 的活 zero-byte 记录进入拒绝路径，HUP 伴随额外数据或控制同样拒绝并回收全部实际附带 FD。真实同父关闭与仍打开时发送零长的两项要求均落在实际 #7 的 post-FIRST 原生分支。 [独立 ARM64 zero-byte 与 EOF 对照](cutover-native-empty-or-eof-independent.json)
- **M6 关闭。** 中立 `dayu/contracts/host_store_v3_cutover_first_frame.py` 只放唯一 stdlib 共享 codec，`#3` 字节保持原样，实际 #7 先完成原 FD 守卫和 CLOEXEC 恢复才导入。独立核对 `dayu/__init__.py`、`dayu/contracts/__init__.py`、`pyproject.toml` 三个冻结 SHA 完整匹配，父包运行导入只有 stdlib 与延迟导出，Setuptools 已覆盖新模块。实际正常 wheel/RECORD 和 installed direct #7 使用同一 codec；单独无路径注入 Python audit 捕获包括异常被吞下的尝试，另从实际父进程旁路观察真实子。该测试安排排除原 #3 导入副作用和借 tracer 替换亲缘。 [精确 #3 导入反证](cutover-contract-import-audit-independent.json) [设计 L1336](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1336>)
- **安装和授权边界。** 直接入执行的正式 installed #7 raw SHA 与 #4 framed SHA 同源但独立核验，静态十叶不扩容，wheel 的完整 readback 覆盖共同 codec。设计原 L4811 两路都需要 `-B`，并分别证明完成树不可写，或 post-run 全树 byte-equal 加无写入与 pycache 证据。两路都保留已验证安装代与 exact direct exec 身份。正式 `#6` service-manager、ownership、activation、保持同一通道进入 ADMIN、真正受证安装和任何 SQL 均在当前切片外。 [部署 H3 文字](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:4811>)

实现验收仍须拿到实际 wheel 直接 #7、独立 import audit、真实父子无禁用系统调用、正反端点生命周期及原 P0 offline wheel `NOT_ACTIVATED`。原 ARM64 诊断中的 child 是经原 #7 guard 的合成 helper，不能代替实际 installed #7 资格。独立查看现有 VM 的 `ptrace_scope=1`，默认 PATH 没有 strace、perf 或 bpftrace。若采用 ptrace 类观察，需要由已授权合成工具作为真正父进程的祖先进程启动并跟踪后代，保持 Kernel PPID 与 Popen 一致。实际观察工具与结果尚未验收。
