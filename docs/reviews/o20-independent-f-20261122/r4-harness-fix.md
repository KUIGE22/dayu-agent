# S0a r4 M3 当前失败命令上下文修复候选

实际时间：2026-11-22T12:36:33.164714+00:00。root GO b0a71dc7bbafbaa006f42e58c6dc66beaad9cb886d3e3bbddf33288e9cc7c270；独审b77a6acf55e8e56e5af416540bb5a176d85e16426703f2db7bc7d18db155cf91残项。非controller，不commit/下一slice；本候选待独立审查，不自行关闭M3或接受整个S0a。

只从冻结r3两源复制成独立新namespace。CommandContext frozen/slots、argv tuple：在任何raw准备/launch前已有当前name/argv/cwd及PIDrc未知；Popen返回即记当前PID，wait返回才记rc。实际Popen使用同一snapshot argv副本，成功record也取该snapshot，不依赖退栈locals。每个phase用新不可变值；首错后cleanup不再推进/替换primary context。

EvidenceFailure显式持有context；Failures.add只在没有既有primary时接纳抛出内层的当前命令context，清理helper的无命令context不能覆盖它。run每次execute前建立当前候选context，不沿用前一成功PID；成功history独立，成功结束清空当前context。解析/非零rc属于相应命令；纯terminal seal/fact错误的failed_command=None，failure_phase为具体terminal阶段，不假指最后成功命令。terminal有限JSON同时给failed_command和successful_history，明确known/unknown PIDrc。

保留原18首错/close/二进制反例，只作新模块和context字段适配；增加5case：A成功→B known failure、B launch fail、B wait unknown、B cleanup不换context、四成功后terminal写错。精确核原primary对象、secondary顺序、B name/argv/PIDrc/phase、仅1条A历史及无第三命令、terminal-only四成功历史无失败命令。direct execute原反例另断言真实context argv及prepare/launch/wait/sync/resultseal阶段。没有用仅mock成功假称外部业务运行。

首次final唯一session56967 terminal0，strict47088/0实际4文件0error/0warning，指定Ruff47091/0，newtool pytest47092/0=23/0/0/0，coverage47095/0；完整工具line355/371=95.6873%、branch64/78=82.0513%、excluded0。无最终热改/重跑。validation真实SHA f9083f509386c9e9a6bca0477b5555b9df4ec4f149917ab9e359c01917b1b617。

旧codec b018…/test ed421…/README/旧harness8a87…四件完整stat9+flags/bytes/SHA前后相同且等原r2source_map；r3原两源全身份也匹配其旧freeze。旧444/3491未重跑，旧R2/R3 source/raw/docs/metadata未写；新工具结果不是原业务组件算法重验。
