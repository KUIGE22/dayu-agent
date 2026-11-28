# S0a r4 工具实施与实际验证

实际时间：2026-11-22T12:36:33.164714+00:00。root GO b0a71dc7bbafbaa006f42e58c6dc66beaad9cb886d3e3bbddf33288e9cc7c270；独审b77a6acf55e8e56e5af416540bb5a176d85e16426703f2db7bc7d18db155cf91残项。非controller，不commit/下一slice；本候选待独立审查，不自行关闭M3或接受整个S0a。

只从冻结r3两源复制成独立新namespace。CommandContext frozen/slots、argv tuple：在任何raw准备/launch前已有当前name/argv/cwd及PIDrc未知；Popen返回即记当前PID，wait返回才记rc。实际Popen使用同一snapshot argv副本，成功record也取该snapshot，不依赖退栈locals。每个phase用新不可变值；首错后cleanup不再推进/替换primary context。

EvidenceFailure显式持有context；Failures.add只在没有既有primary时接纳抛出内层的当前命令context，清理helper的无命令context不能覆盖它。run每次execute前建立当前候选context，不沿用前一成功PID；成功history独立，成功结束清空当前context。解析/非零rc属于相应命令；纯terminal seal/fact错误的failed_command=None，failure_phase为具体terminal阶段，不假指最后成功命令。terminal有限JSON同时给failed_command和successful_history，明确known/unknown PIDrc。

保留原18首错/close/二进制反例，只作新模块和context字段适配；增加5case：A成功→B known failure、B launch fail、B wait unknown、B cleanup不换context、四成功后terminal写错。精确核原primary对象、secondary顺序、B name/argv/PIDrc/phase、仅1条A历史及无第三命令、terminal-only四成功历史无失败命令。direct execute原反例另断言真实context argv及prepare/launch/wait/sync/resultseal阶段。没有用仅mock成功假称外部业务运行。

首次final唯一session56967 terminal0，strict47088/0实际4文件0error/0warning，指定Ruff47091/0，newtool pytest47092/0=23/0/0/0，coverage47095/0；完整工具line355/371=95.6873%、branch64/78=82.0513%、excluded0。无最终热改/重跑。validation真实SHA f9083f509386c9e9a6bca0477b5555b9df4ec4f149917ab9e359c01917b1b617。

旧codec b018…/test ed421…/README/旧harness8a87…四件完整stat9+flags/bytes/SHA前后相同且等原r2source_map；r3原两源全身份也匹配其旧freeze。旧444/3491未重跑，旧R2/R3 source/raw/docs/metadata未写；新工具结果不是原业务组件算法重验。

## 工程、证据与未证边界

source_map只新harness/test；strict include是当前codec+codec test+新harness+新harness test，实际4，无新增helper源、Any/object/cast/ignore/兼容wrapper/reexport或通用框架。函数参数/返回类型与中文文档保持。新工具仅typed本地证据调度，不改原codec/F/PG/wire/UNKNOWN/来源资格或存储算法。

使用现有绝对Node官方pyright/dist/index.js、Python3.11 venv、指定Ruff E9/F63/F7/F82；不安装、不网络。raw两流在Popen前新OEXCL NOFOLLOW持续FD/正文前64，正常路径wait→分别sync/close→parent→双读后解释；失败主次均显式，保留可得raw，不把部分/无barrier的raw判健康。XML/coverage原件由工具产生，出生未受新FD策略，退出后host同步稳定双读并复制完整bytes至本新sealed validation。19个raw全bytes索引含actual OS argv/env/PID/rc，不把失败context或候选源码命令称发生过未运行命令。

所有新final source与文书按OEXCL NOFOLLOW持有FD、实际64正文前、0444/file+parentfsync/独立双读；首次final后停止编辑，没有r5或自动重启。working两次23pass/strict4/0保持各自raw，不迁移为final。原18代表测试行为保留而不是回填原R3新执行；当前真实23只测试新工具。

G1可信Host/A2/B2交付、G2原origin/required材料和历史ABI、G3部署owner/profile等仍由原owner后续解除；S0b/S1/S2、真实FS store/服务/socket/PG/Host/VM/Clock/reader/peer/actualexport均未执行/准入。原peerSTOP/R8/C3/用户顺序不变，无源5/assets90/产品16或资金操作。M3关闭及source接受只能由独审/controller裁决。本候选完成后停写。
