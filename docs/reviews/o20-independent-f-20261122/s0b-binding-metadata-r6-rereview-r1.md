# S0b R6 command-metadata 独立 code/data 复审

审查时间：2026-11-23T00:19:23.500526+08:00。独立审查者未编写 R6 修复；本次为 R5 finding 的窄复审，不是 controller 接受或仓库全目标审计。

## 结论与 finding 映射

**Open H/M/L：0/0/0。未发现新的实质性问题。M-S0B-R5-01 在 R6 源码与本代实际数据中已完整闭合。**

R5 报告原判 0/1/0 作为历史原件保留，不改写为 R5 通过。此次只闭合 R6 对应缺口：先耐久完整真实 CommandRecord，再独立核回等于本次返回值，再进入 child stdout 的 semantic parse。caller-binding 自身沿用 R5 已成立的 N5 canonical 身份，没有通过别名或新 helper 路由替代。

| Finding | R5 缺口 | R6 直接证据 | 复审状态 |
| --- | --- | --- | --- |
| M-S0B-R5-01 | tool 返回内存命令记录后先 parse，actual PID/wait/argv/env 直到 terminal 才耐久 | R6 L117 实际 h.execute；N5 e9 execute L437–446 完整 result-seal 后才返回；R6 L119–123 双独立完整读、payload 与实际返回值全字段相等、known nonzero 检查；L126–134 才读并解析工具 stdout；三件实际 result 全部核对一致 | CLOSED，open 0/0/0 |

## 全新驱动及异常路径

完整阅读 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122/workspace/tmp/o20-f-s0b-binding-metadata-r6-20261122/binding_driver_r6.py` 149 行，并只读 AST 核对；重读实际 N5 qualified e9 的 execute、Failures/EvidenceFailure、exclusive/seal/close 相关正文，核定 SHA 仍为 e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc。未执行驱动、helper、probe、测试或工具。

- R6 不再复制 Popen capture 循环，L114 固定三工具，L117 直接调用 qualified h.execute。此次 driver 的 execute 权限由本代 GO 明确授予，仅限 strict/Ruff/N5 probe；probe 本身仍不调用 execute/run/fixture/pytest.main/ACL/coverage。
- e9 L389–395 对两条新 raw 持续 FD 使用正文前64协议后 Popen，并以同一 Popen 实际 wait；L408–434 仅 known terminal 时封流、逐 FD 独立 close、同步实际父目录及读回。L437–442 将 name/actual argv/cwd/PID/wait_rc/env/stdout/stderr/raw 标记完整记录 seal 到 `<name>-result.json`；result-seal 抛错会通过 L445 finish 失败退出，不能返回伪成功。R6 收到实际返回对象后，L119–120 再以同时独立两个 NOFOLLOW FD 完整读取该文件，要求 payload 全字段等于该返回对象；没有只比 PID、只自报布尔值或以最终 terminal 倒推先前耐久。
- R6 L123 在 child stdout semantic parse 前明确拒绝 known nonzero。metadata result JSON 的解码用于完整记录相等性检查，与 strict/probe stdout 的语义解析区分。strict/probe L126–133 再双独立读取 stdout 并核其完整 FileRecord 等于已耐久 CommandRecord 的 raw 引用，然后才 json.loads。Ruff 没有语义解码，但同样有逐命令 result 耐久/全值比较。
- 异常路径仍由 e9 EvidenceFailure 保留 primary、ordered secondary、原命令 context/raw/lifecycle；R6 L136 使用 h.Failures.add 展开原证据异常，未用新 RuntimeError 覆盖 helper 的首错。e9 首错发生后 phase 不再推进，bounded harvest 不清除首错；UNKNOWN 不 fchmod/fsync/fact-seal raw，只逐关父 owned FD，不重启、不把缺退出码推断成健康。正常及异常两个 raw FD 的 close 都独立尝试，不不确定重试同一整数。
- 新 read_pair L51–69 在第二 FD open 或读/身份核对失败时仍逐关已取得的 FD；读错为 primary，后继 close 错有序追加。L137 的 source/protected 观察逐件尽力执行，后续观察失败追加，不抹原错。L143–145 的 terminal-write 错误也加入同一账本，再由 finish 保留原首错。此为源码与既有 qualified helper 比较，不冒称本轮新增动态故障注入或重新取得 M01/M02/M03 的 OS 生命周期资格。

## 实际新数据、caller 和 guards

本代 formal driver PID70725，已记录实际 exit0。三条完整命令、环境、双流与逐命令 result 均已只读核对：

| 工具 | 实际 PID / wait_rc | result SHA256 |
| --- | --- | --- |
| strict | 70726 / 0 | 377a2bf7777712e2b70c74bd2088e2b413c8761091d147a54928d523ada7fb1b |
| Ruff | 70729 / 0 | 0c8fe5ca18ece322b4cc0e6ca949c92cdda7ffc112fb83a9247efaa67777c3bc |
| N5 probe | 70730 / 0 | 5eced8e45c773b0b89aa594884df566c70e54712a5cb32cf9e952e481e55720b |

三件 result 原 payload 与 terminal 中真实返回 CommandRecord、final-inputs 中对应 returned_command 逐字段完全相等；包括真实 argv/cwd/actual PID/wait_rc/env/两 raw 的完整长度、SHA、stat9+flags。六 raw 均匹配引用，三 stderr 为空；没有以静态 argv 代替实际 PID/wait 事实。源码顺序与这些实际 result 共同闭合先封定后 parse，不单凭最终存在一个 result 文件推断时序。

strict 实际 filesAnalyzed=6，generalDiagnostics=[]，errorCount/warningCount=0。config 为 strict/Darwin/Python3.11，六个相对 include 逐个展开核对，精确是 N5 canonical/N5 probe/R6 driver 与原 test/store/codec；官方 installed pyright/dist/index.js 和 managed Python 路径正确，没有使用 Python pyright wrapper。Ruff 为 --no-cache --select E9,F63,F7,F82 的这六源，wait0，stdout 为 All checks passed。本审查只读原 raw，没有重新调用静态工具。

三条 env 全值一致且真实 HOME=/Users/wsk；PYTHONPATH 精确为 Wb/dayu/services + 原 N5，保留 -P -B 运行原 N5/binding_probe_r5.py，没有 -I。实际 probe PID 与 command PID70730 一致，safe_path=true，先仅声明两路径 PathFinder 解析，再加入实际 tests/services 只为正常加载原测试定义；真实 test.h/__file__/spec/execute.co_filename/WORK 全指向 N5 canonical，body e9。原 README 的 fresh manual/COVERAGE_FILE/真实 coverage run 命令未改，本轮没有执行该命令。

R6 L95–107 先采 source3/protected7，再核 initial-inputs 的9个既有 pin，source-before/protected-before 两控制件耐久封定成功后 L108 才允许 launch。实际两件 payload 与 terminal 的 before 数组完全一致；source_before=source_after、protected_before=protected_after，所有 full9/flags/裸 SHA 均一致。9个 R5 既存文件记录与 R5 final-inputs 完全相等：N5 canonical/probe/旧 driver、README、store/test/codec、旧2e63 与旧 qualified e9。没有旧件 metadata 修复或热改。

新 R6 final driver SHA30c8a161bafa273cae926fa4931ec77c42426008745e45bcc93c725668deb8d4 与 working2 已验候选逐 byte 相同。source-creation 记录 initial size0/flags0，native_return0，prepared size0/flags64，然后才 body；最终0444/64。所有新 control/result/raw 的写前协议由未改 e9 exclusive/seal 路径支撑，R6 seal 另追加同时双独立完整 readback，未用最终64替代初生观察。外层创建记录明确为 inline 物化事实，不虚构一个事后保存的历史创建脚本。

working 只一次实际验证，terminal7fa9b19647b79ab05dd0590c3c0a9a995ea5d7e03ae266816ef9852eadc5de9b 为 failed=false；初始未运行草案保留。formal source 首次封定后只一次；本报告不补造 R5 缺失的 prior result，也不把 R6 数据并入旧 cohort。

## 冻结身份和审查范围

- Fix GO：Q/controller-S0b-binding-metadata-r6-fix-go.json，SHA f23f834cc332a00a2524e3e88457e964e109a33575adb11bc7beb5c9e05b6acb。
- 原 review：Wb/docs/reviews/o20-independent-f-20261122/s0b-canonical-binding-r5-code-data-review-r1.md，SHA417caa8cf720609339054828b55c25bbe3ad02ac69a9be19ceb3778b068f7cdb。
- R6 final-inputs-r6.json：06854e745a149bd9f55dae0c205466cea0880662a21578407be9fd9b900cc4a6。
- R6 fix-and-scope-r6.md：0acafa5ecf11d60023c1c58a2b65a48f07106fcc1b86ad41134d711d26db4d89。
- R6 final-validation-1/terminal.json：3eb5a3353a433febdb2dee3cbfdaa5007e5041b482e8c9345a255c8c0f9067ed。
- R6 source-creation-r6.json：c156644d0ca48d7e70f357149e8a0ab7d9bf68e0bb8f4fd6a69dd2c6f7aea851。

对 final-inputs 全部60个完整文件引用覆盖的40条唯一路径，加 final-inputs 自件共41件，均先同时独立 open 两个 NOFOLLOW FD，完整读回；用 Python 整数核前后 stat9+flags、命名绑定、regular/nlink1、完整 bytes/长度/SHA，并逐一精确比对冻结引用，全部 PASS。不存在 dup、只读片段或经 JS/float 的纳秒转换。driver 全正文、三件实际 command result 及六 raw、source/protected controls/terminal/config/创建记录均已读。没有为核验重跑 probe/tests/coverage 或扫描不相关历史。

## 残余与权限边界

无新增 open finding 或待澄清问题。本复审闭合的是 M-S0B-R5-01 对 R6 的 code/data 合同，并保留当前 caller-binding 结论；它不是产品测试47/8/21、coverage、新 ACL/部署/来源/OS 资格或整个 F 目标接受。M01/M02/M03 既有 specific proof 保持，不借本轮新结果改写旧判定。G1/G2/G3、peer STOP 及真实源/服务权限不变。

未执行验证工具、probe、产品/合成测试、coverage库、ACL、业务、Host/VM/Clock/peer/PG/network/pip/export，也没有新 workspace 前缀。只读源、metadata、JSON 与 AST，唯一写入是本报告按新 O_EXCL NOFOLLOW 空FD64-before-ANYbody/0444/file+父fsync/同时双独立完整读取的协议首次封定。没有 source/README/index/旧 artifact 修改，没有 commit/aggregate/accept/workflow restart。source-commit hold 的后续处理、source commit 与 aggregate 仍由 Root 根据独立复审作决定；本报告不自行解除 hold 或进入下一 gate。
