# O20 canonical F 纯解码计划 · 独立 planreview R1

审查时间：2026-11-22T17:10:27.887003+00:00（本机系统时钟）。结论：**fail；open H/M/L = 0/2/0**。两项为 accepted-candidate，交 Root 裁决；尚不宜向实现者交付现版。审查者未编写本计划，未启动 workflow、修改计划或实施。

## Reviewed target / 冻结范围

计划：Q/qa/o20-canonical-f-decoder-plan-r1/plan-r1.md，SHA4fecca3627b483472967f236a68a4eff8dfdd7fdee3f9f6edb5aa0b3c2dc8813；inputs SHA bdf74d0e7244a8ad421e48c795edad31a9438b02dd3490e8de1750b7177508fd。Q=/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/host-outcome-recovery-reads-native.lbdz1f9t。

规划 GO f7351bfb85bb3598390287d8d11db57204d003e981bfd53c889e664471d48f8a；original-codec addendum74832d9a5a19435804fe8cc1e30030b111ea3316b01dcbd017d65c6365072ad8。只读基线 O16-O20-Independent-F-S0b-worktree-20261122，HEAD19ce80b5a54b8054c483b57830df96cf85c5bf42、tree778312f051b8270eaf2e13d0b2f408296344ccd4，工作树/index clean。

172项输入均以同时打开、不dup的两独立NOFOLLOW FD完整读取，对fullstat9/flags/bytes/SHA及前后held/named逐项核对，零差异；纳秒全在Python整数处理。读取规划/GO、accepted R1/原R0 wire表/复审/来源索引、Host原请求/结果/A0/叶codec及有关writer时间关系、候选存储/映射边界、原五caller与保守import闭包文本。未import这些模块或执行parser、测试、Host/DB/peer/VM/network，不创建worktree，不改index/源/旧证据。

## M-O20-F-PLAN-01-未修复-[中]-遗漏可从F判断的原发行时间下界

- **位置**：plan-r1.md §6.5 L94、§8 E组 L132附近；原 `dayu/packaging/host_store_v3/runtime_broker_handlers.py:3713–3738,3831–3870`；`dayu/host/host_store_v3_operation_contracts.py:3397–3415`；`dayu/contracts/agent_execution.py:5857–5875`。
- **问题类型**：契约缺失 / 跨块关系验证缺口。
- **当前写法**：§6.5仅冻结 `NO_IO.committedUTC ≤ SEND.committedUTC < authority.expiry`；§6.3依两request构造器验证authority自身时间/形状，§6.4复算NO_IO结果。未列 `authority.issued ≤ NO_IO.committedUTC`。
- **反例/失败场景**：选合法范围内issued=200、NO_IO committed=100、SEND committed=150、expiry=300，保authority13两request相同，以原codec为这些值重算请求、NO_IO结果、SEND Entry/leaf及两Body/哈希。现列时间关系成立，authority自身expiry>issued成立，原结果函数接受正UTC，A0的schema/域哈希也可完整一致；然而NO_IO发生在本authority发行之前。此为源码控制流反例，未实际生成或执行样本。
- **为什么有问题**：原 `_runtime_slot_no_io_rows_v1` L3732明确要求 `issued <= now < expiry`；`_build_runtime_slot_projection_v1` L3862–3869将同一个sample.utc_us用于业务行、结果和A0 committed。该下界完全在F内可判定，不属于必须外查G1/G2的时钟真实性。原request构造器经 `_validate_observation_authority_v1` 只验证authority自身，并不接A0 committed；`_runtime_slot_result_wire_v1` L3408只查原UTC范围，不补issued比较；原archive Body schema/摘要也不补跨块关系。
- **直接证据**：上述原handler显式issued下界与计划L94的缺项；计划L11/§6承诺从F自身可判断的关系，且§6.8没有把此数值比较列为外部资格。
- **影响**：实现者按现冻结清单会接受违反原NO_IO时序的内部一致candidate，并生成12字段投影；后续来源认证可能拒绝，不代替本pure decoder本应完成的原关系检查。此finding不要求引入真实时钟、实时lease或Host调用。
- **建议改法和验证点**：明确冻结 `authority.issued <= NO_IO.committedUTC <= SEND.committedUTC < authority.expiry`（继续保原更窄正UTC界）。新增独立synthetic边界：NO_IO=issued−1拒、NO_IO=issued接受（其余完整合法）、SEND=expiry拒；负例重算原codec/Body/leaf外层摘要，证明拒因该时间关系而非旧hash失配。错误code/block/确定首错顺序纳入既有RELATION规则。
- **修复风险（低/中/高）**：低；仅补既有原关系和定点负例，不改编码/API/信任层。
- **严重程度（低/中/高/严重）**：中。

## M-O20-F-PLAN-02-未修复-[中]-A的强制证据执行依赖被放入B且严格集合不闭合

- **位置**：plan-r1.md §2A L17–36、§2B L40–42、§3 L50、§9 L141–149、§10 L157。
- **问题类型**：切片顺序 / 有限文件与检查集合不一致 / 不可直接实施。
- **当前写法**：A为五个既有文件rename+新增codec-access test，明确A六文件strict/纯codec通过及独审接受后才能B。新validation_controller.py和test_validation_controller.py却放在B新增文件中；§9明确“A的6文件、B最终10代码文件”。同时L147要求所有工具命令由本单新controller执行，所有实际工具源码须冻结/strict；L50还要求“A的新增纯测试”在冷进程import“原合同及新候选模块”，后者是B才新增的decoder。
- **反例/失败场景**：严格依A六文件边界实施，baseline strict/codec tests没有获准的新controller；直接使用旧e9会沿旧W/WORK和固定命令，且计划明确禁止复制旧装配。若先物化新controller及其test，A实际源码已八个，超出A当前冻结集合与计数。若A guard实际import新decoder，又须在A接受前提前物化B。实现者必须自行重新决定切片文件、严格检查数和导入目标，无法同时满足当前几条硬要求。
- **为什么有问题**：这是计划内部顺序矛盾，不是质疑复用已审harness；A本身有真实静态/纯测试/证据门，不能等B才提供它们的执行来源，也不能把实际执行source排除在严格集合之外。
- **直接证据**：L40将二证据工具列B；L141的A6/B10计数；L147新controller强制执行；L36/L157的A接受后B与L50候选模块导入要求。
- **影响**：A要么越权提前做B、要么用未冻结/未strict的工具/错误旧装配收集证据；最终无法按计划核实际filesAnalyzed/测试coverage集合，导致slice接受不可审计。
- **建议改法和验证点**：将已经计划的两件controller源码/test明确为A的前置验证资产，有限源码集合改为A八件、B最终十件（不增加新框架）；分别列A/B实际strict includes、pytest文件及新源line/branch≥80、excluded0的门。A cold-import guard只检查改名原codec与原依赖；B获准后同一guard再检查新增candidate模块。若选择另一等价顺序，必须明确对应文件授权/冻结/计数及不提前实施B，不留给实现者猜测。同步sourceguard/command manifests和Root slice GO边界。
- **修复风险（低/中/高）**：低；重排既定工具与guard的交付阶段，不改product算法。
- **严重程度（低/中/高/严重）**：中。

## 已挑战的 assumptions / 五个审查视角

- **Architecture boundary**：Service→原Host纯合同的单向依赖、candidate无auth/permit、投影不调用投资storage/PG/retained/历史load，均与授权范围相符。六入口rename优于新facade/CBOR复制，原五文件caller清单及脚本文本归一AST门足以限制writer语义变化；没有要求Host反向依赖Service。
- **Best practice**：exact bytes、先限总包/局部长度后切片/旧codec、每offset截断、强canonical reencode、原domain/hash与wrapper区分、全新文件line/branch分别80/excluded0、baseline未知则STOP均正确。issued下界是需补的原关系。原项目未strict的事实不应虚造当前零诊断；已明确真实baseline失败需Root裁决，故不另列finding。
- **Optimal solution**：已有NO_IO result encoder足以重算精确结果，不需要新result decoder；SEND复用原Entry/leaf parser及域哈希，单用途私有decoder+固定candidate projection是合理最小实现路径。
- **Overengineering**：无额外origin signer、回调、permit、框架、root接口、兼容alias或动态loader；证据工具复用e9/r4而非新造通用runner。第二项仅要求把必要工具前置，不建议扩为新平台。
- **Overcoupling**：A名称演进有精确五文件边界，B单独候选解析；当前验证资产顺序是实有跨slice耦合缺口。源/测试/工具静态集合必须在各slice闭合，避免在A先做B或漏工具资格。

## 认可事实与边界

原R1 writer前像27+16+16+32=91B，一次SHA256/lowerhex64，与计划一致；恰12字段和来源不混SEND Body hash/wrapper hash、inner/authority fingerprint、postroot/postM。原R0八块29/112/181/244/466/32/262504/8228合271796，计划正确保留；这是安全相加上界，不假称存在同时最大业务正例。原NO_IO result为7键，由原wire函数重算；不新增schema reader。原A0 103键、key17..98留None/PRIOR_BOOT_ID99保留、pre/post/globalordinal关系及opaque结构/真实来源区别与原源相符。

ordinary import的Host类/engine工具急切导入不等同启动Host。计划区分128模块保守AST闭包和实际runtime模块，承认log级别/内存锁/atexit注册等效果，外部依赖初始化尚待冷进程guard。原模块top-level查找加未来audit/trap与STOP方向合理；此处没有执行import、宣称不存在外部副作用或扩大纯度资格。不能只因重依赖就要求拆中立层。

计划将完整历史closure/真实准入身份、ownerrootFD/ACL、G1/G2/G3、独立PG外持久F、四写/Q32和同批业务目标保留为后续硬门；parser-valid opaque重写仅candidate的反例合乎信任边界，不把它列作认证缺陷。本次两M不能由这些后续门替代，但也不要求本decoder实现它们。

## Open questions / residual owners

两项finding交Root裁决并派planner窄修，独立复审后才可实施；本报告不自行接受、修改计划或发GO。未发现必须由用户新增业务选择才能修复的问题。

- 实施owner：五旧巨型文件实际strict baseline未知、外部import IO/依赖可用性未知；按现计划实际失败STOP带raw/规则回来，不能压诊断/安装依赖凑绿。
- 验证owner：固定各slice新工具/测试来源、真实PID/同Popen有界error harvest、UNKNOWN不封流、主次错误、scandir部分失败与terminal尽力；过去cohort不转归本单。
- Root及原业务/部署owner：G1/G2/G3、真实通道/部署ACL、PG外write-once F、完整历史expected_host、原四写/ACK恢复/C1/O01/Q31/Q32仍OPEN；整目标未完成，原peer STOP保持。

本报告仅首次创建，O_EXCL/NOFOLLOW持续空FD/native64-beforeANYbody/0444/file-parent fsync及双独立NOFOLLOW读回封定；后续停写。

## 首次创建事实

```json
{
  "before_ANYbody_flags": 64,
  "before_ANYbody_size": 0,
  "initial_flags": 0,
  "initial_size": 0,
  "native_calls": 1,
  "prior_durable_intent": false,
  "retrospective": true
}
```
