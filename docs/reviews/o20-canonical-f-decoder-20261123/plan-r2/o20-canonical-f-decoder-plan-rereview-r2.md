# O20 canonical F 纯解码计划 · 独立复审 R2

审查时间：2026-11-22T17:34:35.366918+00:00（本机系统时钟）。结论：**pass；open H/M/L = 0/0/0**。原两M在计划层已修复，无新增material finding。此为独立计划意见，不是实现/来源资格/Root接受或运行GO。

## Target、冻结范围与最终标题映射

Q=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t。

|对象|SHA-256|
|---|---|
|qa/o20-canonical-f-decoder-plan-r1/plan-r2.md|14059285a5296d93651d0ba9c1da4b75efd75016d685a3a0c373c0683b85a52c|
|同目录actual-inputs-r2.json|32b635f57f99bd5b471da52b6d876fff7d3ddf1ef7e58593ff956551def7a21c|
|同目录fix-r2.md|2bb96f840e8d8260cc6fec8bd184aca0bb7935354384e09ca437efd5e83204b5|
|controller-O20-canonical-F-plan-M01-M02-fix-go.json|d547611f83cfb844765a3a4ed55b500eb54b978397b8dba7ab2ebca955ead8a3|
|原qa/o20-canonical-f-decoder-plan-review-r1.md|c9387bbdee166827fd6fa6c6d4909c292a3e549888c3cea33d264d41d3f30fdf|

- **M-O20-F-PLAN-01-未修复-[中]-遗漏可从F判断的原发行时间下界 → M-O20-F-PLAN-01-已修复-[中]**。
- **M-O20-F-PLAN-02-未修复-[中]-A的强制证据执行依赖被放入B且严格集合不闭合 → M-O20-F-PLAN-02-已修复-[中]**。

原R1/report/pins保持历史字节，不追写原0/2/0。审查者不是作者或controller，不启动workflow或实施。完整R2与R1逐段diff核对，覆盖窄修及相邻契约/阶段回归；本轮当前9项input同时双独立NOFOLLOW FD全读，对full9/flags/bytes/SHA及前后held/named零差异，三时间源码与R1相同记录一致。新plan/inputs/fix分别37176/8056/2779B，0444/64，完整双读SHA符合。原172输入是已封上游索引引用，**本轮未重新读取172实际源**，没有夸大fresh范围；Python整数处理全部纳秒，未经JS Number。

只读Git核基线O16-O20-Independent-F-S0b-worktree-20261122仍HEAD19ce80b5a54b8054c483b57830df96cf85c5bf42、tree778312f051b8270eaf2e13d0b2f408296344ccd4、working/index clean（GIT_OPTIONAL_LOCKS=0）。没有import被审模块、parser、测试/静态工具/库/Host/DB/VM/peer/Clock/network运行，没有worktree/index/source/plan编辑、commit/accept。唯一新件是本报告。

## M01 已修：原内在时间关系与真实归因

R2 §6.5明确 **issued≤NO_IO.committedUTC≤SEND.committedUTC<expiry**，issued=authority[7]、expiry=authority[8]，保原committed正UTC/authority scalar界、expiry>issued/start0，不读取当前Clock或lease。原handlers _runtime_slot_no_io_rows_v1:3732的issued下界与_build_runtime_slot_projection_v1:3862–3870共用UTC事实被准确纳入；未误称原request/result codec已接收committed而自动验证该关系。

错误合同可直接实施：先原A0 schema/域hash、request/result canonical重算与authority13一致；再(i)issued下界→RELATION/no_io/NO_IO外层A0起点offset，(ii)NO_IO≤SEND→RELATION/send/SEND起点，(iii)SEND<expiry→同send边界；之后叶关系与投影。原scalar/codec错误保持更早FIELD/A0_SCHEMA/AUTHORITY，多个时间关系坏按(i)→(ii)→(iii)首错，不以来源资格替代可在F内比较的整数关系。

§8与inputs一致，issued200/expiry300的四个完整case为：

|case|NO_IO/SEND|期待|
|---|---|---|
|time-issued-minus-one|199/201|RELATION/no_io|
|time-issued-equality|200/201|完整candidate且12字段独立比对|
|time-expiry-equality|200/300|RELATION/send|
|time-noio-after-send|201/200|RELATION/send|

每例必须重新经原NO_IO request/wire/result、原Body/seal/encode、更新后的NO_IO hash定位、原SEND request/Entry/usage/leaf/结果域/Body重封、F头/长度/物理leaf及H，进入待测decoder前以原codec独立确认canonical/hash闭合。这样拒绝可归因时间边而非陈旧摘要。还单列完整重封的下界+错序多错模型验证首报(i)，不混成四单目标。没有8b占位、writer/rows helper、Host/DB或新F0编码。以上是明确未来实证要求，本轮未生成或执行样本。

## M02 已修：工具前置及各阶段闭合

R2 §2/§3/§9把既定controller V、test VT前置到A，首baseline工具之前已完整保存并冻结实际source/fullidentity/config/commandmanifest；不等B提供执行者。五旧文件F1..F5仍仅六符号rename；C为新codec-access test，D/DT仅B另准后新增。

|阶段|sourceguard及strict目标|pytest|逐源完整line/branch≥80、excluded0|
|---|---|---|---|
|A-baseline未改名|F1..F5+V+VT=7，无C/D/DT|VT|V、VT=2源|
|A-final rename后|F1..F5+C+V+VT=8|C、VT|C、V、VT=3源|
|B-final另准后|A8+D+DT=10|C、VT、DT|C、V、VT、D、DT=5源|

各stage actual filesAnalyzed必须等7/8/10，strict error/warning均0，窄Ruff同stage actual0；只读dependency/向量/GO/config pins另列，不混计include。before/after精确集合且逐pin一致，枚举失败partial/completefalse；JUnit实际非空、fail/error/skipped全0。覆盖率不是新行或平均，逐源保存covered/total/missing，不能因A未准B而提前实现/执行candidate补80。

B入口只取**实际接受的A8**及原strict/pytest/coverage证据，先双开full9/flags/bytes/SHA核相同pins；不编造又跑过B-baseline8。获准物化D/DT后先封B10，首B工具实测10，不拿A8历史结果代替。stage枚举仅选择验证对象，不授B权限；变动/超rename/未知caller/辅助source变化均先回Root。

A-baseline/A-final cold-import guard仅原codec/真实依赖（对应旧名或改名），不得查找/预载/导入B或dummy代替；Root另准且D/DT物化冻结后B才加真实candidate __file__/SHA。guard先audit/trap再普通import，实质IO/启动/依赖失败STOP；不放宽守卫/安装依赖或动态file loader绕过。

原五巨型文件尚无strict零诊断基线仍如实保留；baseline7任何旧源/新工具诊断即STOP，完整raw/规则/源码交Root裁定，不以无新增错误/ignore/cast/Any/放宽私有访问凑绿。各stage工具自身同门，不借未保存脚本采baseline或藏tmp source。原第二项文件授权、证据顺序和计数矛盾已消除。

## Material delta 与无回归检查

完整R1→R2差异仅：时间下界/确定错误归因及重封case；A前置工具/各stage精确源/guard/检查门；修订身份/当前9与上游172观察范围。§4 wire、§5 typed API、§7投影完整正文与R1**逐字相同**，其余改动未引入semantic writer、host ABI或新资格面。

- 六rename仍限定合同/handlers/三app tests五旧文件，更新原调用/注解/嵌入脚本，双向归一body与字符串内AST/域/literal/error/SQL不变，无旧名alias、wrapper/facade/动态loader；额外caller发现即STOP。
- 八块29+112+181+244+466+32+262504+8228=271796、exact bytes/前置cap/长度/EOF、原A0 103键及原域/Bodyhash、request/result/leaf复用保持。NO_IO直接重算旧7键resultwire，未新增NO_IO result decoder或Service CBOR复制。
- writer前像91B一次SHA及原12投影字段/顺序不变；内部一致opaque重写仍只candidate，无Qualified/Authenticated/token/permit/SourceAuth回调。Service→Host合同单向依赖，没有Host→Service、DB/历史capture/retained/PG路径输入或来源补造。
- e9/r4证据原语、raw FD先Popen、actualPID/samePopen wait/有界error harvest、KNOWN先耐久再parse/UNKNOWN不封活流、首错/ordered secondary/逐FD及scandir partial/terminal尽力保持。真实owned子进程与固定mock只能验证工具，不能冒充Host/旧业务资格；不重跑原3491/444/47/68。
- 文书引用无自引/未来hash环：R2 inputs只列9已存在前驱，不含plan-r2/fix自身未来hash；plan可引用先封inputs，fix最后引用已封plan与inputs；各件最终hash由外部读回取得。未预填任何实现/GO/runtime成功回执。

## 五个审查lens、open questions 与残余owner

Architecture：候选数据/投影与来源认证分层、原codec单向复用不变；修复仅补可自判关系，不要求实时Clock。Best practice：canonical重封反例、确定首错、stage实际counts/每源双指标/完整raw和失败STOP使验证可归因。Optimal solution：复用NO_IO encoder、前置既定工具即可闭合，无需新result reader或临场来源拼装。Overengineering：没有新增框架/兼容层/通用buffer/权限callback。Overcoupling：A先独立接受、B另准，工具前置与分阶段guard解除原证据依赖环，未捆绑G1/G2/G3运行。

没有需要用户新增决策的open question或新增material finding。真实strict baseline、外部依赖实际import行为、未跑的stage coverage和向量仍有执行不确定性；实现owner必须按既定STOP给精确raw，而非在计划审查中预言成功。

Root拥有计划接受/隔离树/A实施、A独审接受、B另GO、后续source/data审/本地接受/aggregate；本报告不启动它们。原source/deployment/integration owners仍须补G1 authenticated Job/admission通道、G2完整definer/安装/历史closure、G3原生owner-rootFD/ACL/部署；PG外独立write-once原F、历史独立expected_host、原四写/lease/第二时钟/登录/ACK未知/C1/O01/Q31/Q32与same-cohort完整业务均未闭合。原peer STOP、R8/C3门序保持，整目标未完成。

封定本报告后停写；旧报告保留其历史结论与pins，不自行accept/commit或越过实施门。

## 本报告首次创建事实

```json
{
  "before_ANYbody_flags": 64,
  "before_ANYbody_stat9": {
    "ctime_ns": 1795368875367199789,
    "dev": 16777232,
    "gid": 20,
    "ino": 106448733,
    "mode": 33152,
    "mtime_ns": 1795368875367071663,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "created_utc": "2026-11-22T17:34:35.366918+00:00",
  "initial_flags": 0,
  "initial_stat9": {
    "ctime_ns": 1795368875367125038,
    "dev": 16777232,
    "gid": 20,
    "ino": 106448733,
    "mode": 33152,
    "mtime_ns": 1795368875367071663,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_calls": 1,
  "prior_durable_intent": false,
  "retrospective": true
}
```
