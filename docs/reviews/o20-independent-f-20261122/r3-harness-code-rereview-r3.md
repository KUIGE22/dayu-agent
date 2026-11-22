# O20 F S0a M3 evidence-tool · 独立修复复审 R3

## Scope

仅按root GO c218323fabc3c50b722504262e56b8ef4bbedf9d57ac399ed3745802e63bb95e，复核新的self-contained证据harness、定点18tests及现有首次final原始结果，判断原M3是否闭合。reviewer非controller、非作者；未实现、commit、运行被审代码／18／444或任何工具资格路径，未启动Gateflow。

Wfix=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122。
D=Wfix/docs/reviews/o20-independent-f-20261122。
N=Wfix/workspace/tmp/o20-f-s0a-harness-fix-r3-20261122；O=N/final-validation-1。
Q=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t。

完整走读validation_harness_r3.py L1–442、test_validation_harness_r3.py L1–219，及原r2复审、GO、新source/final-inputs/validation/fix/implementation和必要现存raw／metadata。只新建本报告，旧工件不回写、不热改。既有deepreview方法使用显式handoff路径，不另取Clock时间或委派。

## Findings

### M3-部分修复-仍未关闭-[中]-异常合并会丢失当前失败命令的身份，实际argv也未进入可恢复证据

- **入口/函数**：run()调用execute()；execute在正常CommandRecord形成前或result封定失败时抛EvidenceFailure，run通过Failures.add()展开后形成terminal/外层EvidenceFailure。
- **文件(行号)**：validation_harness_r3.py L122–159、L327–365、L397–435，尤其L148–152、L356–360、L402–410和L427–430；测试L124–162。
- **具体输入／触发场景**：第一条pyright成功，execute返回已持久CommandRecord，run L404将Failures.pid/rc设为该进程A/0。第二条Ruff实际启动进程B后，wait抛原OSError(EIO)，或wait已返回后stdout fsync抛EIO。两流仍依新逻辑分别尝试清理／读取，execute抛携带B及未知rc或已知rc的EvidenceFailure。无需真实资格、恶意输入或修改源码，这就是被修复finally路径应保留的普通失败。
- **实际分支**：execute在L356 failures.finish()抛出，L358正常record尚未构造，L362的ruff-result.json也尚未封存。run L402没有返回值，L403不把失败命令放入records。run L410调用Failures.add(error)，L148–149只展开原事件；L150只在self.pid is None时收error.pid/rc。前一步A/0已存在，故B/未知rc被丢掉。L430 terminal仍输出A/0，L435抛出的新EvidenceFailure也只携带A/0；当前失败命令的实际PID/rc不再作为显式事实保留。
- **argv的直接数据链**：ToolCommand.argv确实有调用时已知完整列表，成功路径CommandRecord.actual_argv也真实存在。本finding不是因为字段名字缺失。问题在上述错误分支中，EvidenceFailure L124–134只有primary/secondary/pid/rc/raw；Failures L141–144无命令记录；失败命令没有CommandRecord返回，因此commands.json仅含之前成功的A。TerminalRecord L87–95及L427–430没有当前命令名／argv，也未引用一个已持久的失败启动原件。execute L334之前未写launch intent/argv记录；stdout/stderr是任意二进制流，不保证自行回显实际argv。因此在fsync或wait失败的这条分支，没有保证可恢复且已记录的实际B argv。result-seal失败分支同样不能假定一个失败／半封定的result已经健康保存了它。
- **预期行为**：GO明确要求“preserve available actualPID/waitrc/argv/raw facts, unknown fields explicit”，并要求错误事件／清理／终态不掩盖原事实。保留A历史记录和B当前失败记录应有明确对应，未知B wait不得被A已知0覆盖；实际argv不能只留在正在退栈的ToolCommand或依靠隐式traceback locals／从冻结源码推算候选命令来补。
- **实际结果／影响**：主异常对象本身已正确保留，失败门仍STOP且不会继续下一条工具；但当前失败命令的可审计身份丢失／错关联。典型wait失败时，terminal的actual_PID=A、wait_rc=0与available_raw中的Ruff流属于不同进程；B的真实PID和未知rc消失。连同实际B argv缺失，无法按本次GO完整复核启动／终态／raw归属，完整S0a source gate尚不能清零。
- **直接证据／不是实际运行失败声明**：上述结论来自同一调用链的具体赋值、条件、抛出及序列化字段；未执行此反例，也未声称首次final真实四命令发生过该故障。作者已诚实声明argv只在ToolCommand／正常record中，这不能补足未生成正常record的异常路径。旧normal PASS不覆盖此分支。
- **测试缺口**：test_run_terminal_failures_do_not_mask_body[unknown] L143在首个execute就抛EvidenceFailure；L158还断言step==1，此时外层pid原为None，未触发L150的已有前一步PID条件。其他body-cleanup也在首步失败。direct execute测试核PIDrc/raw和原对象，但未检查“前一工具成功→后一工具失败”的身份合并／异常argv保留；正常tiny-child成功CommandRecord中的argv不能替代这些断言。
- **建议改法和验证点**：由root另定窄fix，在当前有限工具边界显式保留失败命令实际name/argv/cwd与其PID/rc/raw归属，异常展开不能把已有成功进程身份拿来遮蔽当前失败进程；正常历史记录保留独立归属。实际argv若已知则先记录／耐久引用，不借隐式locals或未完成result假定成功。增加只用mock调度与owned synthetic IO的“首条成功、第二条wait未知／fsync错／result-seal错”反例，断言原primary同对象、全部secondary顺序、A与B事实不会混合、B实际argv可恢复、未知rc明确、raw对应、无第三命令。不得重跑444／业务路径、热改本冻结或自行新代。
- **修复风险**：中，涉及已有错误载体和终态事实归属；无需更改codec／wire／真实存储或新增通用框架。
- **严重程度**：中，accepted-candidate，归原M3继续收敛；不是重开原M1/M2。

## 结论与状态映射

**复审结论fail；原M3部分修复，仍OPEN，开放 H/M/L = 0/1/0。** root尚不宜将whole S0a交付source gate接受为0。已真实修好的主异常／独立close／secondary路径可保留；上述失败命令事实缺口须另门修复和独立复审。

原r2报告r2-s0a-code-rereview-r2.md SHA87dac2541c226e291b487ac8ce1eb5d95ecd51cac38ad8e385798032ff93c574及其0/1/0历史保持，不回写。状态映射为：原M1 codec同包coherence closed保持；原M2 typed/docs/strict范围closed保持；原M3 finally覆盖primary／漏关stderr的核心清理问题已修，但其GO明确包含的available失败命令身份未闭合，整体M3仍未关闭。没有以18tests和高覆盖率豁免直接反证。

本报告不授予G1/G2/G3、S0b/S1/S2或实际F来源、文件存储、loader/socket、PG/Host/VM/Clock/peer等任何准入，也不自行给下一修复GO。

## 精确输入与当前原件核验

|输入|实际SHA-256／事实|
|---|---|
|root M3-only GO|c218323fabc3c50b722504262e56b8ef4bbedf9d57ac399ed3745802e63bb95e；完整读取requirements，不放宽available argv要求|
|N/validation_harness_r3.py|e7e3c360918e238385c770e74a2f017c815ea94015ab712b6fb6854df1cc17a2；18209B|
|N/test_validation_harness_r3.py|b2d95ad5bc92814dc869c6313c56e5362fbc175e6b6dc6788c1b309bcfd31571；13164B|
|D/r3-harness-final-inputs.json|5972e0a63f86f9c6f143bca3afa94d67af6142c09b6b04f3e2f7f8d5e7c65eb4|
|D/r3-harness-validation.json|d5b3c1e646d7b8f4daaccafa3094386065cae94d04517622b895ff26cbea8f8f；195855B|
|D/r3-harness-fix.md|0d5425b0ba95bf9369ee732b9f6f9ba74901a618cd072c163134c584e0a019b1|
|D/r3-harness-implementation.md|f945196568438c6940627cc5b5ca1e6b742724606a4e1e15ef1709e4abaf4226|
|D/r3-harness-sourcecreation.json|f6ea6a5be49271fee455630cdad3f8acfd50d6edb309f99754358aca50648ab5；新源及policy引用，不自引未来结果|

new_source_map2、protected_originals4、upstream_actual3及sourcecreation/validation/fix/implementation/protected guards的当前完整stat9＋flags／长度／bytes SHA均匹配实际原件。protected-before.json与protected-after.json完整bytes相同，SHA53886f290fb5d08981c81817d93c1f1eac5d2d29b6e0860f3cfa401918817b87；其四件数组与旧r2-final-inputs.source_map逐项完全相同：

|保持不变的原件|SHA-256|
|---|---|
|dayu/services/internal/o20_f_ipc_codec.py|b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892|
|tests/services/test_o20_f_ipc_codec.py|ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0|
|tests/README.md|e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3|
|旧workspace/tmp/o20-f-s0a-fix-r2-20261122/validation_harness.py|8a87e05ed3c35d340f2a5763eb5cf47a82c7be9199acf2953b9609fac64c2591|

O/source-before.json与source-after.json完整bytes相同，SHAcd821ca6d299e4030f3727b255ae9a1cc84f09f7ebafafc1090457b1156d25c9；覆盖当前codec/test/newharness/newtest/README五件。没有把旧harness与新harness的source identity或执行成果混同。

## 已修复的首错与清理部分

Failures/FailureEvent/EvidenceFailure显式保存原BaseException对象；Failures.finish以原primary为cause，原事件顺序和secondary列表不依赖隐式__context__。close_fd每次捕获错误仅记账，execute L339–346先逐流尝试sync，再逐流close，第一close失败不再跳过stderr close。sync_parent、stable_raw、exclusive、seal_bytes同样按有限账本收敛，不以finally直接替换原首错。

18个实际测试包含fsync EIO＋stdout close ENOSPC＋stderr close EBADF，断言error.primary.error is primary、secondary准确[first,second]、closed恰stdout/stderr且owned为空；wait异常例断言pid7123、rc=None，不将该direct execute未知终态改0。helper的prepare/write/read/parent及close-only例核原对象、清理次错；无较早错误时首cleanup作primary。run body-cleanup例同时切commands seal、4个fact、source-after seal、terminal seal，断言原body对象与全部7个secondary按预期有序，所有剩余终态步骤仍尝试。

execute先创建两流OEXCL|NOFOLLOW持续FD并在正文前核64，再Popen；正常wait后每流0444/file fsync、两流独立关闭、父fsync和fact双读，之后才构造／封定命令结果。tiny-child正例通过同一真实execute，原stdout为NUL／非UTF8的00ff68656c6c6f0a，stderr为fe657272，测试断言逐字相同、实际PID>0、rc0、fact相同且raw_fsync_closed_before_parse=true。没有把这些正常证明外推到M3 finding中的失败命令记录路径。

当execute抛错时run L410跳出命令循环，不启动下一资格命令。run的commands、各source fact、source-after及terminal分别尝试并积累secondary，不再因某个finally seal/fact中断后继清理。上述修正均有实际branch测试和完整源码依据。

## 工程范围及实际首次final结果

新harness仅依赖stdlib，未import/reexport旧driver，不是兼容facade；Failures只服务本有限工具，不接受任意用户回调／通用修复。18个实际函数（包括方法）均有中文参数／返回／异常说明和类型，使用有限TypedDict与union，未通过Any/object/cast/ignore削弱检查。顶部个别r2/三源说明未同步属于非实质旧文字，实际EXPECTED_STRICT_FILES=4且真实config包含codec、codec test、新harness、新harness test；未据旧文字缩scope。

|已发生工具|实际PID／wait rc|具体结果|
|---|---|---|
|official Node pyright|44880／0|strict实际4文件，error0/warning0；Darwin/Python3.11；extraPaths同时含internal与新工具根，无新增stub/ignore。|
|Ruff|44882／0|仅既定E9/F63/F7/F82，四个同选源；不冒称全规则。|
|new-harness pytest|44884／0|仅新harness测试文件，JUnit18 tests、failure0/error0/skip0；未运行codec测试文件。|
|harness coverage json|44887／0|唯一key为workspace/tmp/o20-f-s0a-harness-fix-r3-20261122/validation_harness_r3.py；完整line319/335、branch61/76、excluded0。|

完整行率319/335=95.22388059701493%，分支61/76=80.26315789473684%，均>=80；combined为92.45742092457421%。JSON保留16 missing lines／15 missing branches，不伪称全覆盖。真实coverage.stderr205B只是“Wrote JSON report to ...”，不是诊断为零的空stderr，不作为隐藏故障或全无输出来表述。

当前19个raw_originals都把完整bytes base64收入validation；本次逐件解码、长度／SHA、实际原件完整stat9/flags及bytes比较均相同，未调用coverage库读取／重算。关键原件包括：

- commands.json：eef5da3e6758df5b9a7ac47796cc6ec9a98b04b456ea1dc8eb14b84456036aa9；四次真实argv／PID／rc与actual_commands一致。
- terminal.json：613d4ced47eec560b55bd7f785672bde83a85bb234f3a07faa21580c6448711a；本次normal failed=false、errors=[]、PID44887/rc0。
- pyright.stdout：3cdd4e1909ea207c003606e9a344ba53a42f51f5c17000c318ef49008c3de611。
- pytest.xml：ce5fb8d7bc6a133e2f6cf0ee993711000a62111e984f1b209d614d3fc7ede74f；18个实际case名吻合参数矩阵。
- coverage.json：8a8b52da93c4f1a2a8adba8a25da89f44ad70075635c10df1148418f94ecac0b。

normal terminal的known PID和空available_raw是该次正常run事实，四个完整CommandRecord在commands.json；它不能证明execute早抛时也会生成这些记录。作者关于argv边界的诚实声明保留，但不构成GO要求的例外。

本轮没有运行任何测试或工具。旧r2真实444／strict3／codec551lines+40branches仅按87dac原复审与其固定source provenance保持历史；新18／319+61不是旧444迁移或新codec算法验收。未重跑444或原3491；working-validation早期诊断及unqualified文件保持历史，不替代首次final freeze。

## Open Questions

无阻止M3残项判断的待问事实。root应裁决上述accepted-candidate并明确新的窄fix／输出根／允许集；现有冻结不能热改，reviewer不自行设计或授权下一轮。

## Residual Risk与门状态

- 整体S0a source接受建议仍NO，原因是明确的失败命令事实归属缺口；codec M1/M2已关闭和旧当前产品数据不因此倒退为未验证。
- direct execute未知wait时rc保持None，这一局部正确性不保证外层已有前命令身份时仍正确；本finding覆盖的正是后一组合边界。
- 首次final18与coverage是真实已有结果，但测试未覆盖先成功再失败；分支>=80不是生命周期全覆盖或错误证据完整性的证明。
- G1可信Host/A2/B2同会话交付、G2原origin／完整HOST_INSTALL／历史closure ABI、G3正式部署profile/UID/OID/root继续硬前置。S0b/S1/S2、真实F生产／存储／loader/socket、PG/Host/VM/Clock/native/peer/source资格均未获本门准入。
- 原peer自动拒绝STOP／R8/C3／用户顺序／O20四写/Q32及完整目标保持独立，不以此小工具PASS拼接cohort或绕过资格；不重试、改名、换root或转路由替代。
- 本次仅本地源码／原件／JSON／AST／哈希／metadata只读与本新报告创建；未读.env／credentials、未宽扫HOME，未改旧source／报告／权限／flags，未执行pip/FSstore/PG/VM/Clock/Host/peer或任一受审命令。报告完成后停止，不推进下一slice。

## 本新报告首次正文前已返回的新FD事实

```json
{
  "new_O_EXCL_NOFOLLOW_continuous_FD": true,
  "flags_before": 0,
  "flags_before_body": 64,
  "native_calls": 1,
  "native_return": 0,
  "dev": 16777232,
  "ino": 106192444,
  "uid": 501,
  "gid": 20,
  "nlink": 1,
  "bytes_before_body": 0
}
```
