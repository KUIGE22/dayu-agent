# S0b strict audit r4 独立窄复审 R1

结论：**PASS，本次new open H/M/L = 0/0/0；M-S0b-03 CLOSED。** 原M-S0b-01、M-S0b-02 CLOSED保持。结论仅覆盖本次严格audit枚举修复、相邻runner收尾及真实本地合成证据；不是整体goal/来源/部署资格接受，不自行accept/commit或进入后续门。

## 身份、固定对象与只读范围

reviewer为原M03报告作者、非r4修复作者；旧store/test作者身份不替代原产品独审。原产品完整独审 `s0b-code-data-review-r1.md` SHA `8688fe5b6385be58c0608931761b3fea5553d413cf8ad9fa5efa73473e4dafa0` 的范围保持。

Wb = `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122`。
N = `Wb/workspace/tmp/o20-f-s0b-strict-audit-fix-r4-20261122`。
Root GO `controller-S0b-M03-accepted-strict-audit-r4-fix-go.json` SHA `2583cceeea579dc104e5ee80c5e6afdeebc564e96eb0af652bf5d674cbf2f4ab`；原r3复审SHA `d65848c1957ba59f4938b5082918cf6dd413a7ac96599ad815a478399c992416` 保留原字节。

完整读取GO、实施报告、新runner/test全源及r3→r4相邻diff；closed controller/child新副本与原已审源逐字相同。只读本代固定输入、formal原双流/result/JUnit、21固定case与必要working失败原件；无源码/测试/库执行、无新进程或fixture创建，没有扩大重核旧283/产品套件。

| N/source-final源 | SHA256 |
| --- | --- |
| lifecycle_controller_r2.py | e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc |
| synthetic_child_r2.py | b33c1a8de4a3f5f1bc1692770352f3c8762563a1df31a8e3dffaeb915127a892 |
| focused_runner_r4.py | 3c1befa71a4c3df1ca80bc9eb9120207197e2dfcde5a5afda1f6c78a1119321e |
| test_runner_r4.py | 27f8c750c057f7edddc0084b15782b105759a0bede50e9249ad2ceca8db00d8f |

## M-S0b-03 最终标题映射：CLOSED

原题意：Path.rglob吞底层EACCES，部分或空audit集合被声明枚举完整。

新runner:154–220不再使用rglob/walk等吞错枚举。audit_paths只接受本ROOT/本run/synthetic形状；ROOT、run、synthetic及递归子目录用owned FD、O_DIRECTORY|O_NOFOLLOW相对打开。目录named/held全stat检查及前后epoch检查与当前scope绑定，不跟随symlink或扫描其目标。

`audit_names` 独立处理scandir-open、next、entry-name、iterator-close。next异常保留之前取得名字，明确complete=false，仍处理已观察分支；iterator-close错误也加入原对象/实际阶段。`audit_visit` 对entry stat分别捕获，失败不跳过其它entry；子目录打开/绑定错误只阻断该分支，可访问兄弟继续。symlink只nofollow stat识别并作为边界错误，不进入目标；不支持的entry kind也拒绝。目录after/close分别捕获；iterator和owned FD各独立close一次，close后状态未知不盲重试整数。root/run FD的失败与关闭各自记录。

`AuditEnumeration`保存partial paths与有序issue(path,stage,error)，任何issue置complete=false。run:263–273把每个底层原异常交既有add_error，再对可访问audit逐件observe，最后仍尝试terminal。若有原UNKNOWN carrier，原primary/context/raw/lifecycle对象与cause保持，枚举错误仅后继secondary；若无早先primary，实际底层IO先错成为primary，ctx空而不借之前成功工具。M02的报告失败载体和不可用性处理保持；M01闭合的execute没有改动。

AST差异实核：原已存在定义仅Report、audit_paths、run改变；新增AuditIssueNote/AuditIssue/AuditEnumeration/audit_names/audit_visit。原add_error/observe/protect/equality/snapshot/RunnerFailure等AST保持。原13回归对应7个test函数AST逐项相同，新增8个case证明实际下层枚举路径，而非以新mock整个audit_paths替代修复。

## 实际21项回归与目标命中

formal runner实际PID63911/rc0由本代fixed input及交接记录绑定。三command和其独立result完全相等：strict PID63913以官方Node/pyright dist/index.js分析4源、error0/warning0、rc0；Ruff PID63915选定E9/F63/F7/F82、rc0；focused PID63921只新test_runner_r4.py、rc0。已核原双流与封存JUnit：**21 tests / 0 failures / 0 errors / 0 skipped，stdout实际21 passed in 0.13s。** 本复审未重跑。

13个旧直接受影响runner模型回归与8个新增case分开计数：

| entry | 新case/实际拒绝点 | 实际终端观察 |
| --- | --- | --- |
| 14 | 实际目录scandir(fd) EACCES，无原carrier | failed=true；scandir-open errno13为primary；complete=false，保4条partial |
| 15 | 同底层EACCES，有原UNKNOWN | 原primary/lifecycle保持；EACCES secondary；complete=false，保4条partial |
| 16 | 实际iterator next第一条后EIO | scandir-next errno5；保mid已见子分支与可访问sibling，共4条partial |
| 17 | 实际dir_fd相对entry stat EIO | entry-stat errno5；其它audit继续，共5条partial，complete=false |
| 18 | 合法真实nested树 | complete=true/issues空，精确5个audit，不靠空集正例 |
| 19 | 自有symlink指向synthetic外的同case自有目标 | symlink-boundary、complete=false；5条合法partial，目标inode未被scandir |
| 20 | 实际iterator-close与ownedFD-close注错 | 原UNKNOWN保留；iterator EIO再directory ENOSPC有序；close只一次，5条partial |
| 21 | 实际synthetic相对open EACCES | directory-open errno13为primary，complete=false/partial空，terminal仍建立 |

新测试spy围住真实os.scandir(fd)/next/os.stat(dir_fd,follow_symlinks=False)/os.open/iterator.close/os.close调用点，仍委托真实其余IO。故不再是r3仅替换整个audit_paths抛错的不足；原旧whole-function用例只作为13回归之一保留。fault原对象、原carrier引用、错误顺序、remaining source/protected/audit/terminal尝试有实际assert，21个JUnit id与inputs的固定entry-1..21顺序一一相等。

entry4/5/9/13故意报告写ENOSPC，terminal真实不存在；index明确expected unavailable，不补造正文或健康默认。其余17个terminal存在，所有index摘录字段与实际文件解析相等。模型PID64001/65001是test受控值，不是真实child资格；本代没有新增真实synthetic child，不重跑/重归原M01的actual6child/old8。原KNOWN raw及UNKNOWN在测试内保引用和顺序，不从这些模型值构造OS事实。

## 模型集合与外层authority范围分离

formal runner:233创建同run的synthetic与test-cases两个不同目录；242仅将test-cases传给受控模型fixture。每个entry的runner.run仍严格枚举它自己的synthetic，包括含symlink的失败树。外层authority只枚举 `N/final-validation-1/synthetic`；该目录本次只读NOFOLLOW目录FD列名确实为空，terminal/index明确其0 audit和models_not_authority_outputs=true，模型根另列 `.../test-cases`。

因此外层合法空scope不声称21个模型都成功，也不替代五audit正例/受阻分支数据。固定case证据是index按期望21 id逐项列出，非glob发现多少就宣称多少；symlink留在entry19模型输入，另lstat记录链接自身，完整stat与index一致，不读/跟随目标。本复审仅lstat该link，无跟随打开。此分离不扩原source/业务授权，也未将负例从其自身严格验证路径移走以假绿。

## 固定数据、历史失败与DAG

`N/final-inputs-r4.json`：192731B，SHA `7578cff622029b74e83787f21abead29eec6dabb22010f82121cc71d63f2f7c2`。
`N/fix-and-implementation-r4.md`：4892B，SHA `45795bb7f0ff886d41c9f503346a0fdd9d34021dd2d7b02ef308a8aa742952f2`。
`N/source-creation-r4.json`：8613B，SHA `b87ad0e9dce561a12e3c735526cfc1f7b70592d3f8c20a4bb228c296a1958824`。
`N/final-validation-1/terminal.json`：27686B，SHA `fd0cc766726d718424bbf65ca8bc8e975f6c659191512842410376ee2cc7a467`。

本代index与formal terminal中 **78个不同固定FileRecord路径**逐件双独立O_RDONLY|NOFOLLOW FD完整读取，核FD前后与named full stat9+flags、bytes/SHA全部匹配；涵盖最终源、controls、三命令双流/result/JUnit、21case存在终端/所引audit、必要旧pins与控制原件。全部ns用Python整数，未用JS float；case absence、link lstat与outer empty scope另按各自类型核，不强行把link当regular SHA文件。未将working早期可变源record套到当前文件上伪称历史字节独立冻结。

另外只核三轮working terminal及其focused stdout，共6固定原件双FD字节/metadata/SHA，保留失败口径：working1 focused实际20pass/1fail，raw明确误注close导致run-body/parent-close ENOSPC先于预期模型carrier，整个run失败；working2 pytest21pass但outer正确拒其authority树中留存symlink，整个run failed=true；working3采用test-cases分离后21pass且整个run成功。未将working1/2升级或删除，早期源body未另有不可变副本的边界照实保留。

source-before/after及protected-before/after完整相等；旧store SHA `45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d`、test `d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19` 与closed ctl/child原完整pin保持。没有改产品或重跑47/444/3491/coverage。

DAG为GO/原review/closed源→本代source-creation与source4→formal control/raw/result/JUnit/固定模型case/terminal→实施报告→final-inputs；self SHA由外部交付，无futurehash/自引。历史working终态只作事实输入，不成为新资格；最终源来自working3通过的相同bytes，封后一次formal无热改。

## 64-before-ANYbody与残余范围

source-creation保每个最终源的新dev/ino initial size0/flags0、native返回0、同FD仍size0/flags64及最终0444 pin。closed exclusive实际代码持续新OEXCL|NOFOLLOW FD，先准备64再首写，seal_bytes随后0444/file+parentfsync/双读；source/control/raw/report沿该路径。没有用最终64倒推历史，也不捏造每一个raw/control FD的独立逐syscalltrace。首次物化为实际inline管理调用，不另发明未保存harness源；正式执行的4个typed源全部已保存且strict4。工具自产XML/cache不迁authority，JUnit为独立sealed snapshot。

本次没有新material finding，M-S0b-03 CLOSED，M01/M02 CLOSED维持，new open **0/0/0**。仅可建议Root接受本窄工具修复；未slicecommit，尚不可aggregate接受或宣告整体goal完成。原产品独审、旧47与旧coverage仍属其原cohort，不借本21模型重归属。

G1可信真实producer、G2原history/required closure、G3真实Linux owner/root-opener/ACL部署均未准入，原peer STOP不变。无Host/VM/Clock/peer/PG/network/service/funds或新workspace直属目录操作。本review只新增本报告，原件与metadata不改；封定后停。

## 本报告首次新件创建观察

```json
{
  "created_utc": "2026-11-22T15:09:58.875686+00:00",
  "initial_flags": 0,
  "native_calls": 1,
  "before_ANYbody_size": 0,
  "before_ANYbody_flags": 64,
  "dev": 16777232,
  "ino": 106413415,
  "mtime_ns": 1795360198875297395,
  "ctime_ns": 1795360198875677065,
  "prior_durable_intent": false,
  "retrospective_creation_fact": true
}
```
