# S0b controller lifecycle r2 独立复审

结论：原 **M-S0b-01 CLOSED**；新 open **H/M/L = 0/1/0**。本次工具修复整体尚不能建议接受：新 focused runner 的终态收尾会以次错替换已知首错。实际八项 focused 测试成功事实成立，与该尚未覆盖的失败路径分开记录。未执行任何新测试、子进程、服务、产品入口或远端操作；未修改受审源、旧原件或其 metadata。

## 身份与独立范围

本 reviewer 是旧 store/test/controller 作者，不以自身旧实现证明产品独立通过；本次独立对象是另一作者的新四源和本轮 focused 数据。原完整产品独审 `s0b-code-data-review-r1.md` SHA `8688fe5b6385be58c0608931761b3fea5553d413cf8ad9fa5efa73473e4dafa0` 保持原结论与权威，不重审或重新归属旧47项结果。

Wb = `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122`。
新工具根 N = `Wb/workspace/tmp/o20-f-s0b-harness-lifecycle-fix-r2-20261122`（此缩写仅供阅读，实际文件均以绝对路径从 index 获取）。
控制 GO 为 `controller-S0b-M-S0b-01-accepted-harness-r2-fix-go.json`，SHA `ecc10673dccd4fdd81200586a24c6dbc21fd25c47048d58da2d424cd9d12cf65`。

已完整走读四个 `N/source-final` 源、旧 controller 到新 controller 的全部 diff，核实际 strict/Ruff/focused 双流、三个命令 result、JUnit snapshot、六份 scenario audit 和固定输入关联；没有仅凭类型计数或测试名称作结论。

| 新源 | SHA256 |
| --- | --- |
| lifecycle_controller_r2.py | e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc |
| test_lifecycle_r2.py | 6aefc5b7beb357b807af8d562fac9a8716c8a67f5d2c1e5e03451219d85204b7 |
| synthetic_child_r2.py | b33c1a8de4a3f5f1bc1692770352f3c8762563a1df31a8e3dffaeb915127a892 |
| focused_runner_r2.py | 0bd6a4b9d25792b0248683ff44a8bc6fa67f2490115f89f6982d1b932023586f |

## 原 finding 映射：M-S0b-01 CLOSED

原题意：旧 execute 的 postspawn wait 异常后没有收割同一子进程，仍无条件 seal raw。

新 `lifecycle_controller_r2.py:380-446` 在成功返回 Popen 后保存原对象、不可变 actual argv/cwd/PID/phase；首次 wait 异常保留原 exception object，在同一 process 上最多一次 `wait(timeout=1.0)`，不重启或猜 kill/rc。后继 harvest 成功仍以原 wait 异常为 primary；后继异常按发生顺序成为 secondary。首错时 context.rc 保持发生时未知，后继已知 rc 单列在 lifecycle，未倒写首错。

仅实际 rc 已知才逐 FD fchmod/fsync、分别 close、父 barrier 和 fact；UNKNOWN 只独立尝试关闭两个 parent-owned FD，不对仍可能有 writer 的 raw 作 fchmod/fsync/readback seal。`EvidenceFailure`、`Failures.add/finish` 和旧完整 run 的新 terminal 字段传递 lifecycle；外层类本身不会把前一成功命令替换为当前失败命令。原 run 的逐项收尾保护仍在；新 focused runner 的不同缺陷另列下节。

AST 实核变更仅 `TerminalRecord / EvidenceFailure / Failures / execute / run`，新增 `ChildLifecycle`；额外固定 Wb 是新 source-final 布局必需，新增 HARVEST_SECONDS。其余旧顶层函数/类 AST 保持；没有新增 store/runtime bypass、CLI 授权入口或业务语义。

## 新 finding：M-S0b-02 — focused runner 的收尾 I/O 替换首错并丢失 lifecycle carrier

严重度 **M**；状态 **OPEN**。位置：`N/source-final/focused_runner_r2.py:85-90`，核心为 86、88、90。

第85行把 execute 的 EvidenceFailure 展开到 `failures`，原 primary、失败 actual argv/PID/phase 与 UNKNOWN/KNOWN lifecycle 此时仍完整。但第86行的 source-after 列表推导、`protect()`，第88行 audit 枚举/fact，以及第90行 `write_report()` 都位于 try/except 之外。任何一个后续 I/O 错会从 run 直接抛出，既不 `failures.add`，也不 `failures.finish()`；已有首错载体只留在即将丢弃的局部变量。后续独立 fact 和 terminal 尝试也被跳过。

具体静态反例：同一 Popen 的首次 wait 抛 EINTR、bounded harvest 超时，execute 已带真实 PID、原 argv、UNKNOWN 和两条 unsealed path 抛 EvidenceFailure；第85行接住后，第86行首个 source `fact()` 的 NOFOLLOW open/read/fstat 抛 EIO，则实际向调用者抛出的变为该 EIO，而不是以 EINTR 为 primary、TimeoutExpired 和 EIO 为有序 secondary 的载体。terminal.json 不被尝试，已知 UNKNOWN/PID/未封路径不能通过本 runner 的正常终态合同交付。即使所有 fact 成功，第90行报告持久化失败也同样使已知 primary 被新报告异常替代。此为直接控制流结论，本复审未执行注错、没有把推导反例冒称 actual 失败。

这不推翻本轮实际8pass：当前三工具均 rc0、source/protected/audit/report 收尾实际成功，没有观察到该 EIO。也不重新打开已经修好的 execute 原 M01。但 GO 明确要求首错永为 primary、后错 secondary、外层传播实际 lifecycle；实际 formal 入口必须遵守，不能只验证 `Failures` 类的孤立展开。现有 `test_outer_failure_accumulator...` 只测 accumulator，没有穿过这个 run 收尾窗口。

建议的最小后续范围：仅修 focused runner 的独立 source/protected/audit fact 与报告失败的聚合/尽力收尾；即使报告写失败也通过显式 EvidenceFailure 向调用者保留原对象、实际 context/lifecycle，并将该失败列为 secondary。所有无先前 primary 的收尾错误正常成为 primary；不可假写成功 terminal。加直接 runner 入口的 fact/terminal 抛错回归，含原 UNKNOWN 载体保持。不要为此改已闭合 execute、store/test，或重跑47/444/3491。该建议不授 implementation 或新执行权。

## 实际 focused 数据与 UNKNOWN 边界

正式 terminal `N/final-validation-1/terminal.json` SHA `81c87fa6e68b271ea03747dbc6afe8958631f17e95f5e188e3152bfc72ee935d`：failed=false。已核实际命令 argv/cwd/HOME/双流与三份 result 一致，strict PID58426 为官方 Node + pyright/dist/index.js、actual4/error0/warning0；Ruff PID58435 选定 E9,F63,F7,F82、rc0；focused PID58436 只运行新 test_lifecycle_r2.py、rc0，JUnit tests8/failures0/errors0/skipped0，stdout实际8 passed in 2.20s。没有调用旧 controller.run 或旧 product47 测试；本次没有另起重跑。

| 实际 scenario | child PID | controller 返回事实 | 首错与后继 |
| --- | --- | --- | --- |
| known_oserror | 58438 | KNOWN / actual_wait_rc0 | 原 EINTR；同一 child 第二 wait(1.0) 成功，仍失败 |
| known_interrupt | 58439 | KNOWN / actual_wait_rc0 | 原 KeyboardInterrupt；harvest0 不清首错 |
| unknown_False | 58440 | UNKNOWN / rc null | EINTR → TimeoutExpired；两 close 均尝试，seal calls为空 |
| unknown_True | 58447 | UNKNOWN / rc null | EINTR → TimeoutExpired → stdout ENOSPC → stderr EBADF，有序且独立 |
| success | 58449 | 正常 result / rc0 | 实际 argv/PID 和 sealed 双流；无失败 context |
| result_failure | 58451 | KNOWN / rc0 | result-seal EIO；保当前命令/PIDrc及两个 raw fact |

另两测试为未成功返回 Popen 的 launch-failure（不造 PID/终态）与显式外层 carrier 展开；所以8测试对应6实际 child，未把 fake/纯值测试计为真实 child。

UNKNOWN 两测试实际先断言 child.poll() is None，再记录 controller 返回时的 lifecycle/双 close/0 seal call；之后测试自己写 release、独立 wait0。audit 忠实区分这两时刻。58440/58447 在 controller 返回时仍 UNKNOWN，后来的 test cleanup0不能回填为 controller rc0。当前只读观察两流仍0600且字节完整；这只是测试释放后观察，不是故障瞬间快照、durability证明或历史 seal。已核其内容为实际固定 stdout start/end 与 stderr，未修改/补 seal。

## 固定数据、旧保护与 creation 证据

`N/final-inputs-r2.json`：23971B，SHA `c6ec8347e2942133111b2fb4ee73eb009c88a452458e2464e890a57dde72d1e5`。
`N/source-creation-r2.json`：6033B，SHA `0b7cff05f7db12424e6b1b8dd63450765e4757cdfb4b73256f520264ce80eb55`。
`N/fix-and-implementation-r2.md`：4074B，SHA `f4d542ea788f27c161e988c57196d834a0d6a91e45952a8997a09362a25dd4d1`。

从 index 提取的 **32 个独立路径**逐件两次独立 O_RDONLY|NOFOLLOW 打开，核 open 前后/路径完整 stat9+flags、byte_count 与 SHA，全部与 pin 一致；全部 ns 用 Python 整数比较。包括四源、15 final artifacts、六 audit、source-creation、实施报告、GO 与旧保护 cohort。source-before==source-after，protected-before==protected-after。三份命令 result 与 terminal.commands 完全一致；JUnit为已封 snapshot，未把未封 generated XML 冒称 authority。

旧 `s0b-final-inputs.json` SHA仍 `5ed2c50a2956a0d30621b2e3996f1df353d0e7501bd68c2a8370125f23b65474`。其 source_map、protected_files、protected_guards 共 **16 个不同路径**另逐件双 NOFOLLOW FD 全 stat9/flags/字节/SHA 核对一致；其中 source/test 精确为 store `45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d`、test `d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19`。旧 controller `2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740` 和旧 terminal `4ead28e2c5d70955ff7d24c47bfa13497d4cb1494963f876a199454f32de00f2` 也保持本轮 index 的完整 pin。未宽扫历史树、未追加旧47证据到本轮测试数。

DAG 为 GO/旧 cohort → source4/source-creation → formal controls与双流/result/audit/terminal → implementation → final-inputs；final-inputs 不包含自身摘要，报告 SHA 由外部交付，不引自引用。source-creation 四条记录保留各源相同 dev/ino 的 size0/0600/flags64 prebody事实与最终0444 pin；exclusive代码在返回可写FD前核0B并native64，seal_bytes之后才body/0444/fsync/双读。当前最终0444/64本身不能证明历史 syscall顺序；creation记录也不是独立逐syscalltrace。没有补造 raw/control/report 每一FD出生时的独立快照或把本轮测试称作 creation注错已覆盖。

## 保留限制与交付

open H/M/L **0/1/0** 仅指本轮新工具/code-data复审；原 M-S0b-01 CLOSED，新 M-S0b-02 OPEN。旧产品47与旧coverage仍属于旧cohort，不重归属本工具。新focused tests没有运行服务、Host/peer/VM/Clock/PG/network，没有新workspace fixture前缀。G1可信真实producer、G2原history/export ABI及实际required closure、G3真实Linux owner/root opener/ACL部署准入均未获得；原 peer STOP 不变。candidate算法和synthetic证据不代表 trusted F store 或整体业务链通过。

尚未 slice commit，不能作 aggregate 接受或 full goal完成。由 controller 对新 finding分类并另授窄修后独立复审。本报告唯一新建，目标已存在即STOP；持同一新OEXCL|NOFOLLOW FD观察size0，先native64核64后写ANYbody，0444及文件/父目录fsync，最后双独立NOFOLLOW全字节回读。受审原件停写边界不变。
