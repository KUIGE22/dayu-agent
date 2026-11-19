# Host V3 私有 CUTOVER 传输计划独立复审 R2

结论 PASS，开放 H/M/L 为 0/0/0。精确计划 SHA-256 `418ec8ee9ee77dbfb4b4a03c8d795526981509d2502c6781803ba8618d372927`，独立隔离树 `Primary-Host-V3-Private-Transport-worktree-20261120` 干净 HEAD `6cde564ee5caa7446fc8b8e58f1031e2788ff945`，tree `16d058ee630af03efbe558fade948ee3ff5bc0de`。复核原设计 L1332/1334/1336/2566、F0_PRODUCTION、F0_TESTS_DOCS 以及 R1 SHA-256 `42bdd7dc7c212b10ef624178184cb4ed9dc1431f2d03f86714a9b60e136148a1`。

- **M1 关闭。** 严格 argv 且实际 F_GETFD 证明已开后立即接管原 fd，随后核继承 CLOEXEC/唯一 FD/包装；包成功才转 socket 持有，失败只走对应单一清理。还活着的 direct child 证明选中 fd EBADF，另有的活 fd 形态和 flags 保真，从父端独立核 EOF。当前 CPython Darwin 实测 non-socket wrap 的 ENOTSOCK 之后原 fd 仍开，计划采用 raw owner 回收。
- **M2 关闭。** 固定受信解释器 `-I -S -B -c`，真 argv 只含 harness 起点与唯一 FD flag，stdio 只做诊断且私有 socket 零帧。独立实测原 `-I -B` 仍加载 site 和 site-packages，追加 `-S` 后均缺；运行前/后校验 argv，并从精确绝对 leaf 进入，避开真实会 eager import 的两个包初始化。
- **L1 关闭。** 先真 OS 分支再受控平台导入，精确 Unix 空 sockaddr、内核 SO_TYPE、实际 fcntl。Linux 扫描最多五合法 canonical 名，并只允许 scanner 个体的一条 EBADF。Darwin libproc 明确五参数及返回 ABI、八字节记录、40B 饱和拒绝。独立本机 Darwin 枚举读 24B、五项饱和 40B，SEQPACKET 返回 EPROTONOSUPPORT，无 Darwin native 成功主张。
- **包边界已核。** 现有 distribution helper 的 `_hold_source` 与 `_copy_source` 按五个 fixed root 条目持有 no-follow 源；`_run_stage` 使用 bounded 流、close_fds、owned group 清理。新 test 可在冻结 transport 根复用这些低层函数、`_wheel` 的既有严格 metadata/entry point/host set 核对及其受限环境，并在测试本身增加精确 CLI leaf 的 wheel→venv→source 字节断言。原 `_source_root/_AUTHORIZED_WORKTREES` 没有 transport sibling，此计划保持原路径的 manifest、角色、argv 和 recipe，禁止绕过其入口，现有完整五阶段仍在原获准根跑。分开的临时 console 仍用既有入口、空业务 argv 和 NOT_ACTIVATED，安装子叶不执行。P0 runtime SHA-256 `c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880`，现有 package oracle SHA-256 `cd4720fcfa71cded4b3c58ae38047c166f1528c7311f8537d0aa6cd5d9161c25`。

阶段只冻结私有机械端点和合成 direct exec 的证明。正式原安装父端、production spawn、第一帧、ADMIN、公开 endpoint 均按冻结顺序继续验收。没有源码修改、正式部署、真实业务数据或 live 调用。
