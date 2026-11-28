# F1a 私有 CUTOVER 首帧独立代码审查

结论 **PASS，开放 H/M/L = 0/0/0**。审查对象为 R3 冻结树 `f32ada4c6af009194b38a4bffa9b4fe81b2273a4`，基线 `fdfba5cd273637f11da98d28d092e4282a8b98d3`。独立复核 10 个路径的磁盘 SHA-256、补丁反向检查及 `git diff --check`。全索引补丁 `94296af8373f860e66aad6a3515f4af0bbe5311276beb2cab31f032d7ac30590`，文件清单 `c5fa2d2c7579b6058ae9ea4402912da4b74b9a0227109b039d6ce27b6ac78d3d`。 [最终冻结](cutover-first-frame-final-r3.9vDgxP/source.sha256) [已接受的计划复核](cutover-first-frame-plan-review-r3-20261120.md)

## 实现与发现关闭

- 中立 codec 固定 54B CHALLENGE 和 115B FIRST，并拒版本、宽度、原生身份字段和非规范值。实际 #7 先核继承单一槽、恢复 CLOEXEC，随后导入 codec、测本叶原文件、只发送一次。已接收控制项先归责后验包，真实 HUP 加空读才是成功终止。原 #3 合同、静态十叶与 P0 启动文件均在补丁之外。
- #5 在匿名 SEQPACKET 上先排挑战，再开启 SO_PASSCRED。已知 Popen 存活与独占回收按 `waitid(WNOWAIT)` 核对，两个真实 F0 样本在同一读预算和绝对期限内包围一次接收，并匹配实际消息 ucred、解释器和四个 vnode 槽。父接收的真实 SCM_RIGHTS 在判断截断、控制或期限前清理。真实内核一次实际交付两个 rights 的已有 Linux 分支与已装候选的生命周期、过期和其它拒绝结果一致。
- **L1 已关闭。** 初版对象的公开可写 `used` 能复位，且可从对象普通属性重建。最终对象由唯一模块签发标记产生，事实冻结且不公开，原父通过私有锁原子拿走一次。实测常规复制、深复制、序列化、复位、错误标记、失败后再次消费均拒。这是同一可信模块内的普通持有规则。
- **M2 已关闭。** 初版无条件在所有 Linux 上启动需要狭窄 ABI 和非 root 的正例。最终正例委托真实 F0 profile 判定，外平台及 UID0 直接跳过正例分支，Linux 非 root 只将 `ABI_UNSUPPORTED` 作为退出正例的分支，其余观察错误传播。构建、安装、RECORD 读回、codec 审计和 P0 console 始终在各自原位置。五个专用分支用例均通过。

## 证据

- 独立本地复测了 R3 冻结下的 40 项，4 项平台跳过，257 项筛除。上一冻结树与最终树只有上述 bootstrap 测试文件之差，上一树综合 915 通过、8 跳过，日志 SHA `0b039b45c06936d8d2f3b795c52dd91a54716d16af6116ac751829d80f92dc10`。 [综合日志](cutover-first-frame-final-r2.LjddHF/combined.log)
- 无宿主挂载的非 root Linux ARM64 实际 wheel 绑定四个最终生产 SHA，覆盖 clean EOF、活端零长、错误叶、实际消息发送者错误及过期 5 项。核对原始五份 follow-fork trace，每份只有一次真实安装脚本 exec，均实际读取 #7 与中立 codec，且无新建 socket、bind/connect、派生进程、业务模块或 SQLite 文件访问。四个追加合成拒绝逐项通过，错误 stdio 的 F0/recv 为 1/0，错误 nonce 和执行 ID 都为 1/1，接收后替换 stdout 真实 vnode 为 2/1。最后一项用受控的同父子进程使第二轮 F0 真正出现差异，前三项直接 exec 实际安装的 #7。两份原生结果均无 stderr，实际作用域关闭并回收。 [真实轮次](cutover-first-frame-final-r2.LjddHF/native-probe.json) [四条追加拒绝](cutover-first-frame-final-r2.LjddHF/native-extra-r2.json) [追加脚本](f1-native-controller.iDG4SQ/probe-installed-first-frame-extra-negatives-r2.py)
- 原生 codec 导入审计的独立证据无禁止尝试。无显式 HOME 的同一隔离环境实测 CPython 在 #7 读取前产生两次 NSS socket 连接尝试。真实 child 通过的 trace 使用已核的私有 HOME 和清理后的环境。该 native 条件需要继续绑定正式父的实际安装代和 Popen 配置。 [同环境反证和导入审计](f1-native-controller.iDG4SQ/early.Zhimwq/native-early-receipt.json)

当前审查仅接受该冻结的首帧代码与上述合成资格。正式安装、真实 #6 启动、ADMIN 接线保留后续资格。出具独立审查时，控制器本轮 R3 五阶段 P0 wheel 仍在执行，其最终回执由控制器单独验收。
