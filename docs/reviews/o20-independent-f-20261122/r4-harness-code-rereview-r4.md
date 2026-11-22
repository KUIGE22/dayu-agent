# O20 F S0a M3 独立上下文修复复审 R4

结论：**open H/M/L = 0/0/0；原M3 CLOSED，本次context-only源码/数据复审通过。** 原M1同包manifest/facts coherence和M2 typed证据工具范围关闭状态保持。仅建议controller结合原S0a固定原件接受本修复、再进行其既定整体接受/aggregate裁决；reviewer不自行接受whole unit，不授S0b或任何runtime权限。

本报告在用户恢复active后重新从最终磁盘freeze核对、重新走读原件形成，未复用中断内存候选结论。未运行23/444/3491、CLI、pyright、Ruff、coverage或任何资格工具；未实现、提交、委派或启动Gateflow。只有本新报告被写入；旧报告、源、raw和metadata不回写。

## 精确范围与身份

Wfix=`/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122`。
D=`Wfix/docs/reviews/o20-independent-f-20261122`。
N=`Wfix/workspace/tmp/o20-f-s0a-harness-context-fix-r4-20261122`。

完整走读N/validation_harness_r4.py 1–493与test_validation_harness_r4.py 1–286，比较冻结R3最小diff及直接primitive/调度/序列化消费者，读取GO、旧M3报告、fix/implementation/freeze/validation、19actual raw、source creation和保护原件。依据明确handoff范围，未重开不变codec业务算法审查。

| 实际原件 | SHA-256 |
| --- | --- |
| root GO controller-O20-F-S0a-harness-M3-context-fix-r4-go.json | b0a71dc7bbafbaa006f42e58c6dc66beaad9cb886d3e3bbddf33288e9cc7c270 |
| D/r3-harness-code-rereview-r3.md | b77a6acf55e8e56e5af416540bb5a176d85e16426703f2db7bc7d18db155cf91 |
| N/validation_harness_r4.py，20,802B | dc0ed09721ad5dc53e2564df401e74985d9657278f02480741f17b1c676b7947 |
| N/test_validation_harness_r4.py，18,284B | c8c67df3c2a7f0d4745c2851404ef4377a35c1550b202f4af7fa28f2cb13d1fa |
| D/r4-harness-final-inputs.json | 8fccfad9628e301aa1b4961e75eedf70d6511e6abccff8ff42456270ffb20af2 |
| D/r4-harness-validation.json | f9083f509386c9e9a6bca0477b5555b9df4ec4f149917ab9e359c01917b1b617 |
| D/r4-harness-fix.md | 0bfea43a6a7a5734c0d800c7c480b2904d1e2c608598229329f1ae7f8bbe31e8 |
| D/r4-harness-implementation.md | 8ed6692e5989e6555609eda791880eb1c22fe352e22c8994de497e9adb03eaa3 |
| D/r4-harness-sourcecreation.json | 92abd619cc9f4b7351358ada401f2a24b3a388ced11457fde9a5d844fae1980a |

恢复后独立核freeze中18个实际file records：new2、protected4、R3旧2、guards2、upstream4及creation/validation/fix/implementation4；当前NOFOLLOW held-FD读取前后fullstat9+flags与named和索引一致，长度/SHA匹配。19 raw逐件实际原文与validation完整base64解码bytes相同，长度/SHA/fullstat9+flags相同。所有整数通过Python lossless处理，实际mtime/ctime大于2^53不经JS Number。没有因before/after布尔为true就跳过这些实物核对。

## M3最终状态映射与闭合证据

旧r2复审87dac2541c226e291b487ac8ce1eb5d95ecd51cac38ad8e385798032ff93c574记录的M3首错/漏关问题，在R3修好了primary/secondary与独立关闭，但R3报告b77a6acf仍保留A成功→B失败的当前命令身份缺口。两份旧报告保持其历史结论，不能回写为pass；**本R4是该残项最终closed映射**。

- `CommandContext:129–142`是frozen/slots值，argv为tuple。execute:365在任何raw准备前保存当前name/argv/cwd，PIDrc均None；372行实际Popen只使用这份argv/cwd快照，374行仅在Popen返回后加入实际PID，376行仅在wait返回后加入rc。prepare/launch失败为未知PID/rc，wait失败为已知当前PID/未知rc，后续sync失败仍保留已知rc，均不从旧stage推算。
- `Failures.add:176–184`仅在尚无primary时接纳内层失败context；`phase:186–189`在已有primary后不推进，所以cleanup不能把wait首错改记为raw-close或另一个命令。`finish:191–194`显式传递context/raw/history，以原primary对象为cause；展开事件后保留顺序，不靠隐式traceback locals。
- `run:446–459`每条命令先建立新的当前候选context，故A完成后不会保留A的PID/0作为B默认值。execute早抛时，外层接纳B已携带的实际context；正常命令返回后，解析/nonzero使用该命令事实；仅在语义完成后追加successful_history并清空context。当前有限caller的命令列表与execute的实际argv快照一致，无改argv的执行分支。
- 终态`:476–481`分别序列化failed_command、failure_phase、successful_history及available_raw。所有命令成功后的纯terminal seal/fact失败不会假指最后成功命令；context为None，错误阶段来自实际terminal事件。nonzero仍返回失败，不自动启动下一命令；wait unknown不改成0、不重启。
- 新5case `test_second_failure_context_is_not_previous_success:227–286`覆盖known-failure/launch/wait/cleanup/terminal。A历史只有一条、B名为ruff、argv等于当前调用参数、B PID902或None、rc7或None，secondary顺序精确；断言失败context同对象且frozen不能改，未执行第三命令。terminal-only例四条history、failed_command=None、phase=terminal-commands。它们用mock调度和owned synthetic事实，不冒充真实业务运行；direct execute的prepare/launch/result-seal及wait/sync例同时核真实生产函数的phase、PIDrc和两流清理。

据此，原R3“外层已有A/0导致B身份丢失”和“失败argv只留退栈局部变量/未完成normal record”两个直接反例不再成立。没有以23pass或覆盖率代替源码闭合推理。

## 原首错、primitive IO与工程回归

`close_fd`逐个捕获并记账；execute:379–400分别尝试两流sync、两流close、parent屏障、两流fact，然后才finish。wait/fsync首错不会阻断stderr close或后续可得raw观察，secondary不替换原对象。normal成功只有在两流0444/filefsync/close/parent屏障/完整fact后才形成CommandRecord并解释rc或语义；失败raw不因被观察就被判健康。

恢复后AST逐函数比较，stat_record/failure_note/close_fd/sync_parent/stable_raw/fact/exclusive/seal_bytes/seal_record/json_map/parse_map共11个primitive与冻结R3相同。此次未用context变更削弱普通IO/normal字段错误处理。原18项测试行为保留，只适配新module/context字段；两close EIO+ENOSPC+EBADF、prepare/write/read/parent错误、close-only primary、7项terminal secondary、NUL/非UTF8二进制流和未知wait均仍有直接断言。新增5例不是旧18结果迁移。

当前harness20个函数/方法及测试32个函数/方法均有明确参数与返回注解、中文说明；没有Any/object/cast/type-ignore、反向导入旧harness、兼容reexport、假引用或新增隐藏helper。strict配置实际include codec、codec test、新harness、新test四个文件，未排除新证据工具以求绿；extraPaths指向真实internal和新工具根。validate_semantics文档的一处strict3旧文字未同步，实际常量/配置/raw均为4，此处不构成门弱化或material finding。

## 真实最终证据与不变原件

| 首次final实际工具 | PID / wait rc | 独立从raw核得 |
| --- | --- | --- |
| Node官方pyright | 47088 / 0 | filesAnalyzed4，diagnostics=[]，errors/warnings0 |
| Ruff | 47091 / 0 | 仅E9/F63/F7/F82指定集通过 |
| 新harness pytest | 47092 / 0 | JUnit23 tests，failures/errors/skipped各0，完整case列表含新增5项 |
| coverage JSON | 47095 / 0 | 唯一source key为当前validation_harness_r4.py；355/371行、64/78分支、excluded0 |

行率95.68733153638814%、分支82.05128205128206%；16 missing lines、14 missing branches仍原样保留，不说100%或完整失败面覆盖。coverage.stderr是实际“Wrote JSON report to ...”消息，非空不是隐藏诊断。19 raw中完整命令argv/cwd/env/PIDrc与commands.json、validation.actual_commands逐项相同；terminal.json failed=false、context/phase=None、history4且source_before_after_equal=true。

source-before与source-after完整bytes相同，SHA `9339e011fde1531573b4d539c16a752b6115d15358a6842f620ebd3c9850105c`；commands SHA `bd2f2ecc84758491cba7984893e99abaafce6bb62552b6da159a0b424b6e8e7f`，terminal SHA `1649ed1cf4c044ec2899e499a457098f3178fc05eafe329dea03ce0f7dd41c92`，coverage SHA `15b3d92b44a33db0c6a4d1de956ad162eed442d9886a394230eff3a3da1c2bb0`。

protected-before/after bytes相同（SHA53886f290fb5d08981c81817d93c1f1eac5d2d29b6e0860f3cfa401918817b87），四项数组精确等r2 source_map，且当前原件完整物理身份也匹配：

| 不变原件 | SHA-256 |
| --- | --- |
| codec | b0182aea3c20e6e72496fc76b987be013cb615d9335c6521d72559b996efa892 |
| codec test | ed42155a914c5ec9c966b87826d55ab75260ea816a7973a42bc46a9a428231c0 |
| tests/README.md | e2c38d72918a18d79dd8cf9c585e54a9d99a5f7d19557d0a8842c3562db5aee3 |
| 旧r2 validation_harness.py | 8a87e05ed3c35d340f2a5763eb5cf47a82c7be9199acf2953b9609fac64c2591 |

R3两源当前fullstat9/flags/bytes/SHA也精确等其旧freeze：harness e7e3c360918e238385c770e74a2f017c815ea94015ab712b6fb6854df1cc17a2，test b2d95ad5bc92814dc869c6313c56e5362fbc175e6b6dc6788c1b309bcfd31571。无原件热改或重绑。

旧r2的真实444/strict3/codec551行+40分支作为原固定source历史保留，本r4没有重跑或迁移它们。当前23只验新工具，不是codec算法新验收；XML/coverage工具自产原件从出生不具新FD封印资格，当前validation明确其退出后稳定全读并存完整bytes，未把该限制藏成source合格。working结果保持unqualified，不替换首次final。

## 剩余风险、owner与停止门

本次无开放H/M/L或需要新合同才能判断M3的待问项。controller可据本复审和原M1/M2证据作whole S0a slice接受及aggregate决策；本报告不自授该决策。

G1可信Host/A2/B2同会话交付、G2原origin/完整HOST_INSTALL与历史closure ABI所需原件、G3部署profile/UID/OID/root仍归原owner解除。S0b/S1/S2、F真实store/loader/socket/PG/Host/VM/Clock/native/peer/source资格均未在本轮发生或获准。原peer自动拒绝STOP保留，不重试、不换root/路由替代，不把不同cohort拼成整体验收。纯工具typed/23pass不证明生产来源认证或原F完整decoder。

reviewer只本地读取必要原件/源码/AST/JSON/元数据并创建本报告；未读凭据、宽扫HOME、执行受审代码/测试/业务/网络、修改任何旧源或报告。当前门完成后停止，等待controller独立后续动作。

## 本新报告写正文前已返回的创建事实

```json
{
  "created_utc": "2026-11-22T12:47:36.131257+00:00",
  "path": "/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0a-Fix-worktree-20261122/docs/reviews/o20-independent-f-20261122/r4-harness-code-rereview-r4.md",
  "pid": 48246,
  "scope": "new O_EXCL NOFOLLOW continuously-held FD; actual beforebody only",
  "initial_flags": 0,
  "native_calls": 1,
  "native_return": 0,
  "before_body_flags": 64,
  "empty_fullstat9": [
    16777232,
    106205726,
    501,
    20,
    33152,
    1,
    0,
    1795351656131143129,
    1795351656131241879
  ],
  "future_final_fsync_or_self_hash_claimed": false
}
```
