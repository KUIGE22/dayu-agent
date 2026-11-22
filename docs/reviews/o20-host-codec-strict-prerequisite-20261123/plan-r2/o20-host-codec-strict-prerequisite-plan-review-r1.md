# O20 Host codec strict 前置计划独立审查 R1

审查时间：2026-11-22T19:03:02.296206+00:00。角色为独立plan reviewer，非controller，未实施修复或接受计划。

结论：**fail；open H/M/L = 0/1/0**。仅一项可执行性/语义保持缺口，状态accepted-candidate，等待Root裁决。其它已有硬门保留；这不是38源或后续运行资格通过证明。

## 目标、绑定与已核事实

- 计划：/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t/qa/o20-host-codec-strict-prerequisite-plan-r1/plan.md，SHA aee26c1ad0ff005d16083a46937e920b2255368b8a60b61ac61865240a5295df。
- inputs：SHA c46b2f60223f83a4539d95ad6ccd4c9a0b5c53eb428d3c2b9b98ff5c7102df90；symbol-map：SHA e4d5fd51c1326b44260fb43368c144ee4aaf0ea5d8a06123b9aa0bd257461d70。
- 源GO add6a0d22a6b54d6f89a65fb8e51ac367b61faf39a12d3e6437d66beee17edbb；triage a72a05ab…/actual-inputs aa31b2d3…按inputs完整核读。
- 三规划件、三control及38source通过两个同时独立NOFOLLOW FD完整字节/full9/flags/SHA比对；38均与inputs pins相等，作为文本/AST读取。实际旧strict raw c07d8b84…也读核：7files/457errors/0warnings，457条diagnostics；没有运行compiler重采。
- 373旧qualified和373新qualified均无重复，233非import+140import；65决策为8 MAP/57 KEEP，511反射action中11显式literal rewrite。只读命名空间定义碰撞检查未发现writer_record以外的新同scope目标碰撞。constructor关键字扫描未发现当前原38内需同步的mapped私有field关键字；不据此代替全部运行行为证明。

## M-O20-PREQ-01-未修复-[中]-四个嵌入脚本未冻结inner qualified MAP/KEEP，且它们不经过本门compiler或业务执行

- **位置**：plan.md L9、L16、L18、L38、L47、L65；symbol-map.json literal_and_embedded_script_sites四条，约L907–914、L922–929、L981–990、L1000–1013；mapping[*].references及reflection_and_slots。
- **问题类型**：契约缺失／不可直接实施／动态引用测试缺口。
- **当前写法**：L9声称逐项名单覆盖真实引用和脚本，L16不要求作者临场决定映射，L38要求双向qualified AST含嵌入source；L47同步脚本，L65禁止执行旧owner/capture app测试。可是四条脚本数据只有外层body位置/完整text/SHA/未qualified symbols，qualified_binding均null。373.references没有任何一条落在这些字符串的物理源码范围；内层发生点/receiver owner/具体MAP或KEEP未提供等价闭合。现有511是外层reflection表，不代替这份inner合同。
- **直接证据**：四body本次按文本独立SHA并ast.parse，记录如下（内层受map旧拼写命中的Attribute共14处）：

|原文件|外层literal行|body SHA-256|inner目标Attribute数|
|---|---:|---|---:|
| test_host_store_v3_receipt_history_owner.py | 100 | 571d63463170b2370d8d15034e403ec8b2621ec6807fdd9ac765e37567978483 | 3 |
| test_host_store_v3_receipt_history_owner.py | 1642 | aa086c3b2e57befe683996ab374b6523e1d187c7ae61d1201439be997c272de2 | 1 |
| test_host_store_v3_send_intent_commit_capture.py | 61 | e13e6fdce79c02a1b0d13991bb1c31537e23e917e10ebc06b3293735b9d6abe6 | 3 |
| test_host_store_v3_send_intent_commit_capture.py | 469 | f1dff929793bf56e80fe63081f0b5ba84b55ee4f2a9c4383579c8e8a7884facc | 7 |

  14处精确inner位置（行从body首字节开始、列为AST字节列；physical=outer+inner-1）：

- test_host_store_v3_receipt_history_owner.py: outer 100 / inner 13:16 / physical 112 — host._history_cursor_v1
- test_host_store_v3_receipt_history_owner.py: outer 100 / inner 17:7 / physical 116 — host._HostStoreReceiptHistoryIntegrityError
- test_host_store_v3_receipt_history_owner.py: outer 100 / inner 27:11 / physical 126 — host._HostStoreReceiptHistoryIntegrityError
- test_host_store_v3_receipt_history_owner.py: outer 1642 / inner 18:20 / physical 1659 — held._inspector
- test_host_store_v3_send_intent_commit_capture.py: outer 61 / inner 12:9 / physical 72 — broker._capture_host_store_first_send_commit_v1
- test_host_store_v3_send_intent_commit_capture.py: outer 61 / inner 13:7 / physical 73 — broker._FirstSendCommitScopeObservationV1
- test_host_store_v3_send_intent_commit_capture.py: outer 61 / inner 14:4 / physical 74 — contract._decode_host_store_first_send_intent_request_v1
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 12:10 / physical 480 — contract._decode_host_store_first_send_intent_request_v1
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 14:13 / physical 482 — first._writer
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 15:8 / physical 483 — send._Store
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 16:5 / physical 484 — send._owner
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 16:33 / physical 484 — broker._open_host_store_first_send_intent_database_v1
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 17:13 / physical 485 — broker._observe_host_store_first_send_origin_v1
- test_host_store_v3_send_intent_commit_capture.py: outer 469 / inner 18:4 / physical 486 — send._apply

- **反例/失败场景**：capture outer469，inner14:13（原文件L482）first._writer，应由已存在的tests.application.test_host_store_v3_first_admin_preimage._writer映射到该namespace.writer；不能套history snapshot字段的writer_record。map N182另明确dayu.packaging.host_store_v3.runtime_broker_handlers._HeldHostStoreReceiptHistorySnapshotV1._writer→HeldHostStoreReceiptHistorySnapshotV1.writer_record。两者旧尾名相同但新尾名不同。history outer1642，inner18:20（L1659）held._inspector，又须沿with broker._hold_host_store_receipt_history_snapshot_v1返回的Iterator[_HeldHostStoreReceiptHistorySnapshotV1]确定owner，才能对应.inspector；同一脚本inspector._input/_notify/_proc应KEEP其本来owner，不可顺带公有化。原函数return annotation在handlers L7469–7471；_writer真实函数在first_admin_preimage L366。
- **为什么有问题**：仅知道全局373目标名不足以说明每个字符串内的实际receiver该选哪个目标或KEEP。实现者仍需另作当前未封定的owner推断；漏改这些节点在外层strict中不可见，且本门明确不执行其SQLite/Host业务。把裸body当普通字符串保持会留下旧真实caller；按旧尾名替换则可能错改writer等归属。泛称“以后parse内层AST/不明就STOP”不能替代本GO要求当前冻结的具体发生点合同。
- **影响**：N片不能按现有“逐项明确数据”确定完成；字符串运行迟至另门可能AttributeError/错误owner访问；也可能源归一器与改写器共用同一错误尾名规则而形成假等价。这里没有运行反例，不声称已发生业务故障。
- **建议改法和验证点**：只在新的计划fix代补这四个已存在body的inner发生点表。每条给outer文件/行/body SHA、inner line/column/AST kind/表达式、alias/return owner证据、old qualified、new qualified或明确KEEP owner/reason。同时列内层import、constructor/keyword、getattr/setattr/slots/asdict等出现点的有限处理；例如capture inner19的asdict(origin)也需保公共字段键集合，不能只数外层L257的asdict。未知owner应在计划fix时即STOP回Root，不交实现者自行推断。
  归一合同应明确：对四个body分别parse，按该inner表双向改名，仅许可原typed deltas；normalized AST需与原body一致，所有非目标literal/SQL/domain/JSON keys及KEEP节点严格不变，旧qualified真实调用零残留。原373/38/65/511边界不扩大、不全局替换、不执行旧脚本、不引兼容alias/新运行seam。新修正文书保留本R1原件，独立复审后才能实施。
- **修复风险**：低，限已有四literal的文书映射与归一验收精化；没有业务代码修复或新设计需求。
- **严重程度**：中；status=accepted-candidate，本报告不自行接受finding或计划。

## 其它计划检查与残余归属

Architecture/overcoupling：该前置服务于实际457暴露的private/unused跨模块约定，373传播和38caller有来源；不等于注册新service。计划保NOT_ACTIVATED、package exports/registry、SQL/writer/security/body/domain及新build身份，原B1/Wb seal不修。没有建议抽新中立层/通用loader或宽公共facade；当前M只要求补已经声称覆盖的四body，防止把同名owner耦合进一个全局替换规则。

Best-practice/optimal/overengineering：直接qualified改名+精确类型锚与既有lifecycle复用，比压private规则、删unused、Any/cast/ignore或搬大架构更窄。26非命名诊断按offset注解、九独立容器factory、两可变global、真实phase getter、单处多余cast、typed测试replacement和Popen[bytes]base wait处理，未发现必须改变SQL/编码状态机的直接要求。getter原实现只return self._phase，计划保callee COMMIT_ASSOCIATED后UNKNOWN分支，禁止通过删guard消诊断。

Validation/sequencing：L46先38+V/VT=40 expanded基线、P absent，任何新诊断STOP且回Root分类；L49/55最终41严格0 errors/warnings、Ruff41零，V/VT/P逐源line AND branch>=80/excluded0/skipped0。未用“no-new-error”替代严格0。首formal失败不热改、不自动新代、首错/UNKNOWN/durable-before-parse及逐FD清理均明确。它们是将来硬门，不是本审取得结果。

边界：pure import先audit/trap、无SQLite/Popen/socket/应用写；VT短child仅新owned synthetic语境，不能冒充Host。factory隔离与phase transition若真实class在合法纯构造边界无法直接建立，L61明确STOP，不准SourceAuth stub/object.__new__认证假体/SQLite刷覆盖。该未决由实施owner/Root处理，不在本审授权绕过或以模型替代实测。

A/B：L75只在Root独立source/data/aggregate实际接受F41和原6codec-access纯向量后supersede受阻A；原457失败不改写A7/A8通过。B须新GO重绑accepted pins及另准D/DT，候选43来源，B语义/G1G2G3/Host/Clock/peer STOP未解除。

尚未取得/不声称的事实：expanded40实际compiler结果、41最终结果、合法pure import/构造与逐源coverage、373改后实际逐引用/全部AST body等价、真实Host/SQL/Clock/peer及B运行。本轮按Root要求在已成立M交付后停止，不为逐条复述373而扩大审查或把余项写绿；后续作者文书fix及独立rereview仍须核原残余，Root才可裁决计划接受。没有其它已证H/M/L，open精确0/1/0。

## 本次动作与封存

只读JSON/源码/AST/native metadata；未compile、import目标、运行测试/DB/Host/Clock/peer/VM/network，未改source/plan/index或commit。仅新本报告，路径按本次handoff唯一allowlist覆盖技能默认docs/reviews命名，不另造第二artifact。时间来自实际本机时钟。

本报告新FD实际准备事实（retrospective，不伪造更早durable intent）：

{
  "before_ANYbody": {
    "ctime_ns": 1795374182296912745,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106463091,
    "mode": 33152,
    "mtime_ns": 1795374182296742827,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795374182296876578,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106463091,
    "mode": 33152,
    "mtime_ns": 1795374182296742827,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_calls": 1,
  "prior_durable_intent": false,
  "retrospective_only": true
}

完整正文前已核flags64/size0；正文后0444、file+实际parent fsync、close后两个同时独立NOFOLLOW FD完整bytes/SHA/full9/flags读回。自SHA只由交付外报，不写自摘要环。结论fail，修复/接受/后续运行都由Root独立裁决。
