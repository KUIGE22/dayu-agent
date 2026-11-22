# S0b canonical R5 caller-binding 独立 code/data review

审查时间：2026-11-22T23:52:58.684867+08:00。审查者为独立 fix/review agent，未编写本轮 binding；仅只读审查及首次创建本报告。显式冻结 work-unit，不是仓库全部源码审计。

## Findings

**Open H/M/L：0/1/0。当前 caller 接线完整；本轮验证驱动仍有一项中风险证据顺序缺口，不能据本报告解除 source-commit hold。**

### M-S0B-R5-01：actual command/PID/wait 仅在解析之后持久化

- 位置：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122/binding_driver_r5.py:70`、`:101`、`:106`、`:109`、`:121`、`:122`；具体缺口在 tool 返回 command record 与 main 首次 parse 之间。
- 合同：GO `controller-S0b-canonical-helper-binding-r5-implementation-go.json` requirements 明确要求 “stdoutstderr rawFD before Popen actualPID wait durable beforeparse”。
- 当前行为：tool 完成 raw 文件 fchmod/fsync、各 FD close、父目录同步和 fact 后，在 L70–72 将 CommandRecord 作为内存 dict 返回；main L101 把它 append 到内存 commands，随后 L106 解析 strict.stdout、L109 解析 probe.stdout。actual argv/env/PID/wait_rc 的首次文件写入是三项工具和 source-after 完成后的 L121–123 terminal.json。pyrightconfig 不能替代它，没有 actual PID 或 wait_rc。final-validation-1 实际仅包含 pyrightconfig.json、六个 raw 双流文件和 terminal.json，没有逐命令 result/receipt。与原 e9 execute 的 L440–445（先 seal `<name>-result.json` 再返回）相比，新有限 tool 省略了该耐久步骤。
- 反例：strict raw 已经成功封定后，在 L106 parse 期间进程退出，或其后在 terminal 创建前崩溃，磁盘能保留 raw，却没有已知 PID/wait_rc/完整命令环境的耐久记录。probe.stdout 的自报 PID 不能证明 Python child 的 wait_rc，strict.stdout 本身没有实际工具 PID。此反例由可达控制流证明；本审查没有执行注错、probe 或测试。
- 实际证据：final terminal 中 strict PID68077/wait0、Ruff68083/wait0、probe68084/wait0 均存在；其时间顺序仍是上述源码确定的 parse 后统一封定。报告保留这些实际成功事实，不推定历史中发生崩溃、不把现有 raw 判作丢失，也不将最终文件的存在倒推成 parse 前耐久。
- 影响：违反本轮明确的 raw-first command-evidence 合同，进程中断窗口可丢失已观察过的终态，不能完成该验证驱动的 code/data 接受。
- 最窄修复建议：只在后续另授新证据代中，于 raw 已关闭/同步/readback 后、任何 semantic parse 前，以同一正文前64/O_EXCL协议耐久记录该命令完整 argv/cwd/env/actual PID/wait_rc/raw 引用；该记录失败即停，首错/后续清理错误保持分离。无需修改 byteexact e9 canonical、产品 store/test 或 README 的正确绑定。旧 R5 原件不可热改或补写成历史 prior evidence。修复与新的执行权限由 Root 决定，本审查不授权重跑。

## 已核调用链和当前结果

审查根 N5：`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-canonical-validation-r5-20261122`。

1. 完整阅读 final canonical 528 行、probe45行、driver128行；审查现有 test 的普通 import/fixture 路径及 test/store/codec 的顶层 AST 与 internal 包初始化。没有执行这些模块。test L19 为普通 `import s0b_validation_controller as h`；fixture L99–107 自然使用 h.WORK/h.execute，并读取 COVERAGE_FILE。产品源码身份未改。
2. probe L15–20 先要求 safe_path、显式 PYTHONPATH 和 sys.path 首两项与服务目录/N5 完全相等，且 PathFinder 仅用这两项核 origin；L22 只为加载原 test 定义加入 tests/services，L23 正常 import 实际测试。随后核真实 test.__file__、test 全局 h.__file__/__spec__.origin、execute.__module__/co_filename、WORK、W、HARVEST_SECONDS 和 e9 body SHA。无 wrapper/reexport、模块别名或伪造 __file__；正常 import 缓存不是手工 sys.modules 接线。
3. 实际 probe argv 为 managed Python `-P -B` 加真实 probe 路径；safe_path=true。原脚本父默认注入被排除，不能靠其默认 sys.path[0] 假阳性；没有使用会忽略 PYTHONPATH 的 -I。实际 raw 指向 N5/s0b_validation_controller.py，body e9。新增 tests/services 路径确用于原 test 定义，独立 PathFinder 证据先于它，实际 helper origin 仍是 canonical。probe/main 无 fixture/execute/run/pytest.main/ACL/coverage 调用；导入 pytest 仅定义 fixture/marks。store/codec/internal 顶层没有 Service 启动装配，原 helper main guard 不触发。
4. README 当前 SHA a07d1f053e2d05c7ec1c5c10c570cb32c801e09cfc0e3a9c230670d3558ff006。与 readme-before-r5.md（fa41cebc…）逐 byte 比较，S0b L579–593 之外前缀和后缀完全相同。新段提供 managed Python 的真实 coverage run --branch --source=internal.o20_f_record_store -m pytest，保留 --noconftest、addopts/pythonpath 清空和明确 rootdir，COVERAGE_FILE 为 fresh manual-run.XXXXXX/.coverage，JUnit 同新目录；helper 路由为服务目录+新 canonical 根。命令明确是未来获准手工复现，scratch 不冒称权威或历史47的新资格。本审查未执行该文档命令。
5. WORK=Path(__file__).parent 自然得到 N5，未来 fixture evidence N5/<新夹具 basename>/ 的 namespace 已由 GO 明确批准；原真实 fixture 仍使用 /Users/wsk/workspace 下新名。本轮仅接线验证，没有创建该 fixture、ACL 进程、coverage 或重跑47/8/21。
6. final terminal 实际 driver PID68076；strict68077/wait0，filesAnalyzed=6、generalDiagnostics=[]、error/warning0；Ruff68083/wait0；probe68084/wait0。config strict/Darwin/Python3.11 include 精确是新3源与原 test/store/codec3；Node argv 使用已安装官方 pyright/dist/index.js。六个 raw 的长度/SHA/stat 全匹配，三 stderr 均空。这里认可实际原始结果，M-S0B-R5-01 的写入顺序仍 OPEN。
7. raw 由 h.exclusive 先空FD核验 flags0或64；若0，仅新FD native fchflags64，重查 flags64/size0 后才 Popen。tool known terminal 才 seal raw，UNKNOWN 保留未封现场；各 owned raw FD 独立 close，不不确定重试同一整数。原 wait 错误留在有序 events，bounded harvest 不清除首错；main 捕获 EvidenceFailure 并保留 primary/secondary/raw/lifecycle，terminal-write 再错通过 Failures.finish 保先前 primary。未确认第二项独立阻断；上述分析不声称已动态覆盖本轮错误注入。
8. source-creation 逐件记录初始 size0/flags0、native_return0、prepared size0/flags64 和最终身份，三源均为 working2 的 byteexact 新副本。final canonical e9 与旧 qualified e9 完整 bytes 相同；原旧2e63 helper、旧 e9、store45bc、testd776、codec b018 保持 final protected_before/after 的完整 stat9+flags/SHA。当前3源/sourceguards 均与 terminal/final-inputs 匹配。初生顺序既有创建记录与 h.exclusive 源码支撑，未用最终64代替初生观察，也未冒称重放过 outer materialization。
9. working1 strict67430/wait1 的实际失败和旧 raw 保留；working2 strict67672、Ruff67676、probe67677 均 wait0。final 是另一次且只一次本代验证，未将 working1 失败改写为成功。

## 精确冻结与只读核验

- GO SHA：b918102ae7c65e3b33be09fad09de039a67849217d5394fbf0b3b5ef558b02d3。
- triage SHA：0fb6b816d53f035f12b7be8718356366851a3de28d420ba5bd3a27d03c06577c。
- source-commit-hold SHA：b8426b093fafbd40bb3355fbb1f31ddb4f2ee62fdd0920fa3e8370b095496da3。
- implementation-and-scope-r5.md：3aac636da6c64fdc9085a5376a131978e4b5cbbdb60a65cab08b1b649e33c768。
- final-inputs-r5.json：7aff8f2cbd6725685f32d2ec1dd59b83c44fe5e05b2f6f1ae25c064221bf4c14。
- final-validation-1/terminal.json：bca68391d5a0f48ed374ae16c8e89708fc2bb570a80f10b446ec4a6d9dc9a2db。
- source-creation-r5.json：f30af785d361a3b69a393e6feed97f4e166dad37c5f12223ca4ca638de36b266。
- final canonical：e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc；probe：8f5feab4cab2ec0832485317f1f68496b66ee396c215cea365031c56ff71dc0a；driver：eb820c94340ec4bfd0656ab167a09fc78d9805dabb614f9d2577fa7c6216205d。

对 final-inputs 除 working_history 之外的24条唯一文件路径/37个引用，以两个同时打开、互不 dup 的 NOFOLLOW FD 完整读取，逐件检查前后 stat9+flags、nlink1/regular、命名 inode 绑定、完整长度与 SHA，并精确比对所 pin 记录，全部一致。final-inputs 自件另双独立 FD 完整核对，0444/flags64，58816 bytes，SHA 如上；mtime_ns=1795362237501631110，ctime_ns=1795362237501641944，无 float/JS 转换。两件 working terminal 仅作既存失败/成功历史必要读取和 SHA 核对，没有重扫历史代或改旧 pin。

## Open Questions、残余和边界

无待用户澄清问题；确认缺口已有直接源码和 GO 证据。M-S0B-R5-01 的处理归 Root 后续窄授权，本审查不作实现或运行。caller-binding 命题与 raw-before-parse 证据合同分开：前者当前完整，后者尚未通过。

本轮只执行标准库文本/JSON/AST/SHA/stat 读取及本报告首次创建，未运行 probe、pytest、coverage库、业务、服务、ACL、VM/Host/Clock/peer/PG/network 或新 workspace 前缀。未改 README/source/index，没有 git add/commit/accept/aggregate；Root staged163 的提交决定和 hold 保留。M01/M02/M03 已关闭的 specific proof 不被重新打开，旧 pins/47/8/21 资格不追认；完整未来 G1/G2/G3 与 peer STOP 不变。报告不构成 source commit 许可或完整目标接受。
