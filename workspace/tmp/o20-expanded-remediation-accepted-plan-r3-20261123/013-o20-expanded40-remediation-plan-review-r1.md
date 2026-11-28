# O20 expanded strict 补救计划独立审查 R1

## 结论

**Fail，open H/M/L = 0/2/1。** 220 个新增 owner、原 373、49 路径、604 条名称缺口与 141 条类型决定均可对回原证据。进入实施前须明确递归 JSON alias 的 Python 3.11 写法、新验证实际加载的快照代码与 N5 来源，以及四内嵌体的新旧表优先级。原 A 与 E40 两批失败及已有接受记录按各自范围保留。此结论只关乎计划就绪。

## M-O20-EXP-PLAN-01 · 未修复 · [中] · 递归 JSON alias 在 Python 3.11 普通导入时先读取未绑定自名

type-decisions.json:780–786 的 JSON_exact_deltas 首项给出 TypeAlias = None | bool | int | float | str | list[HostStoreJsonValueV1] | dict[str, HostStoreJsonValueV1]。plan.md §4 将它作为精确类型表示，且实施与纯验证都要普通 import。原 host_store_v3_quiescence.py:3 的 from __future__ import annotations 延迟的是注解。这个 alias 的赋值右侧仍在模块加载时求值；两个递归参数中的 HostStoreJsonValueV1 在首次赋值前未绑定。因此直接照精确表声明会在当前候选入口发生 NameError，使新纯验证与所有该模块 caller 无法走到预期合同。

修订 exact delta，明确固定至 Python 3.11 合法的前向引用，例如递归 list/dict 的参数用字符串引用自名。保留 None/bool/int/float/str/容器完整域、C1 八个 expected annotation 字符串、五个原 loads、既有守卫、错误顺序和序列化。当前可由语言规则和源码决定，无须执行该模块来确认。实施风险低。

## M-O20-EXP-PLAN-02 · 未修复 · [中] · 验证工具的 pin 没有覆盖其实际加载的代码

plan.md §5.4、§6 规定实际 e9 普通 import，以已钉来源、file/SHA 及捕获事实核对，也允许按旧 E 的监督模板复用。冻结的旧 E validation_controller.py:20 顶层已普通 import h，310–312 才比 h.__file__、h.execute.__code__.co_filename 及源 SHA。当前计划没有交代新 V 如何早于使用确认正常导入路线、活动 bytecode cache 或已加载模块，也没有把普通候选包纯导入的实际代码约束落到可执行的有限规则。

固定 managed Python 3.11 本机 importlib/_bootstrap_external.py:1021–1069 在正常 SourceFileLoader 中可以读取 cache；1076 的 dont_write_bytecode 只限制写入，733 的 _fix_co_filename 可以按当前源路径恢复 code filename。因而完全相符的 file/codefilename/.py SHA 元数据仍不足以证明实际执行的是被钉代码。此处影响唯一 N5 捕获资格和仅候选代码的纯验证边界，也会让表外错误误归到候选。普通包 seed manifest 与文件身份关卡应留在原 Root 实施准备环节。

修订计划，给出固定路径在正常导入前的精确解析、实际可加载的缓存和已加载模块排除条件，以及导入后身份和不符即停规则。只钉既有 e9 和获准的候选/实际依赖路径。保持普通 import，不增加动态 loader 或改写旧 cache/e9。允许的有限纯回归应明确覆盖真实路径和不符合来源条件时的拒绝。实施风险中。

## L-O20-EXP-PLAN-03 · 未修复 · [低] · 新内嵌体 MAP 和旧 KEEP 字段同时存在而未定义明确优先级

symbol-map.json 的 four_body_qualified_overlay 中，EH100、EH1642 的 exact_changes 仍各是旧 4、1 行。新 action 判定实际分别需要 6、3 行。物理 EH100:111/124 与 EH1642:1656 上 X121 三处，以及 EH1642:1664 上 X122 一处，都已有完整新 old/new token、owner 和叶坐标，也仍在同一行写 rule=KEEP_NO_BOUND_MAPPING。all_identifier_occurrences_MAP_or_KEEP 的有效 action 和 binding_map_id 可推得新结果，旧 exact_changes/counts 没被同样清楚地标成 R2 历史字段。未来正反核可以从表中直接取不同合法表面输入，误用旧表将漏掉四个真实调用点。原 R2 的历史证据归属不受影响。

将唯一实施输入明确限定为新 occurrence 表的 action + binding_map_id，或给旧 exact_changes/counts/rule 加不可混用的历史标识。使表间规则无冲突，并核新计数 18 qualified + 1 原 HISTORY_POISONED。四 body owner 和哈希值均已核实，无需另设计新映射。实施风险低。

## 原件、边界与实际诊断

四目标的完整 SHA-256 与字节如下。

|文书|字节|SHA-256|
|---|---:|---|
|plan.md|21,144|0cdc7628cef59e9b75de78af46c976f1797438d39d9009d4986e527e14429e96|
|inputs.json|161,199|b2124e1d591114aa03483525d11c8daceaa2013bd5a5afa7327fbfb518cb1554|
|symbol-map.json|2,079,419|7a0b9a434beed3a700d3d643a426d5b639837a46fa132389a487a57a016845b3|
|type-decisions.json|211,513|6fc68d532f21ceb46bb0688bf3affedea68774b7fa2b653fd7d26936ab82e5b2|

实际 Root GO 1016aaa1… 和 C1 amendment 43a2bba2… 逐字节核符。四目标及 inputs 的 197 个分析文件、一个第三方事实、20 个前件、49 个源 pins 和实际 N5 去重 223 个路径。均以两个同时独立 NOFOLLOW FD 完整核字节、SHA、Python 整数纳秒的 fullstat9/flags、named/held 前后身份。另依固定旧 baseline ref 核原 A V/VT/raw/terminal 及 E40 before/result/raw/terminal。四目标均 0444/flags64，未补封任何旧件。文书 DAG 为 map/type → inputs → plan，自身 hash 外报。

实际 E40 原 controller PID 89526、owner session 66688 wait1；真实 strict PID 89527 wait1、cwd 为原 N5 Wb，真实原流和结果先耐久。原 JSON filesAnalyzed 40、error 1643、warning0。逐条独立比了 triage 的 1,187 个 raw index、路径、rule 和 range。442 为旧373覆盖，604 为缺绑定，141 为非名称类；三组互斥且和为1187。604 个序号在 map actual rows 唯一；141 个序号在 type groups 唯一并逐行等于 triage，合计 14 个类型/控制类别、10 个编译规则。原 triage 全部 16 类还包含两组名称类。归因记录与 6,339 条引用行没有按同一口径重复加总。原 A 的 457 与旧 E 里的 456 个旧签名及 1 个不再出现的 VT 诊断各自原归属保持。

## 符号和类型实核

- 原 R1 确为 373 映射、65 个旧 MAP/KEEP 决定、511 reflection 和 15 literal/body 站点。组合表 593 个 ID 和新 qualified 逐项唯一；原373的六条 effective qualified 演变仅来自本计划已列祖先类名改变。逐个核了 220 个源定义上下文。用 197 个已列候选对直接 import、模块 Attribute 和静态 module reflection 做独立 AST 对照，测试到的直接闭包无缺项；同 scope 现有声明扫描未见碰撞。实际 49 写域等于旧38、4 provider、7 caller 的不重叠并集，七件以真实引用为界。18 KEEP 原 raw index、qualified owner、原行号指针逐项与旧 triage 一致。51 own-slot、40 selector/keyword、7 asdict 的决定均按本 owner。未把外部同名字段或未入表动态调用升级为允许改写。
- 四旧内嵌体均按原外层 AST 与实际 token 读到，decoded body 长度、body SHA、原 token SHA 全符。用 19 个被选叶 token 的物理位置和内层 AST 重算新正向 AST SHA，EH100/EH1642/ES61/ES469 为 6/3/3/7，共 18 MAP + 原 HISTORY_POISONED1。ES469 原 commit 转义在允许替换的范围外，asdict 与 `**o` 的原 public 字段及区分两个 writer owner 的规则具备精确条件。另 EB26 的原 body/token SHA 和物理单叶吻合，其他 SQL、exit43 和字面保留。父代文书仍是 15 站点，EB26 是额外 caller。未来 worker SHA 按实际封后字节读回、先 worker 再单次 handlers digest，不注入旧 f059 的资格。
- 32 个 typed callback 决定逐项找到原 lambda，含第203行开头的多行 setattr，其 lambda 在第205行。参数形状、原表达式 AST、所属词法范围与目标签名对回原件，新增局部函数名在对应作用域未撞。原故意错返回、pytest.fail 的 NoReturn 和原捕获值不改。十个 container factory、四空 frozenset、单个四键精确 kwargs TypedDict 不扩大操作。psutil 实际 create_time 定义和源码文档支持 float 端口，保原 Process 构造、float 转换与 except Exception 返回 None；实施仍需实测受控静态结果。
- buffer 原 raw_view 与 member 源码域允许只读同格式 memoryview 零拷贝比较；offset/cap/content/error 的原序保持。total 和本地 result 只准源可证明不可达分支变换，实际 process.returncode guard、close/finally/checkpoint 原路继续。七个 nullable 入参、两个 TypeGuard 和 ports 的输入注解不替换原授权和断言，修改的是明确披露的 typing ABI。
- C1 amendment 固定八个 raw DTO 字段和对应八个 _C1_EXPECTED_HOST_DTO_FIELDS 字符串。逐项核原定义行和 expected 锚，编码体、受保护枚举、已验证 scope 与权威类型都在保留侧。Denied 的 scope 先过原 exact str/None 和 hash 守卫，后用原可达 str/None 值存储；PersistenceError 禁止泛宽。递归 alias 修订仅处理普通加载求值。

## 次序、验证与剩余责任

49+存盘 V/VT=51，最终+P=52 均为许可范围推导。实际普通包种子 manifest、未变依赖和执行根属于另授 Root GO 的硬前件。原计划有先 E 新基线、后 Root 裁定新诊断、再切 N/T/验证的边界。任何表外诊断保 raw 后停，避免扩大 49 或新 owner。禁止以不完整包、原树同名旧模块或临场安装维持通过。类型和名称双向等价、实测 strict0/Ruff0 和新 V/VT/P 完整 line 与 branch 均≥80/excluded0，各在获准的后续门证明。纯验证仅新源，无法合法纯构造 SourceAuth 或遇到应用副作用即停。工作代与正式代区分，首次正式失败保现场。测试、Host/peer/Clock、授权后端和旧 49 业务执行均不靠本计划取得。

原计划的真实 N5 唯一执行器、Wb cwd、真实 HOME/PID、known nonzero 原耐久结果与 raw 先于 parse、UNKNOWN 不猜或改回、primary/secondary/独立 close 均有明确合同。PLAN-02 只涉及其加载身份。没有理由为已证命名与静态类型改动增通用捕获框架、兼容 facade 或运行时审批，有限分片与保留原件足够。

Open Questions。由 Root 裁决二中一低及对应有界计划文书修订，固定可加载来源证据和内嵌表唯一优先级。整包种子仍按已指定归属在实际实施 GO 前闭合。

Residual Risk。实际 E51/final52、最终指标、普通包加载、全代码/数据审查和 aggregate 不曾执行。B、Host/Clock/peer 与 G1/G2/G3 保持未授或未闭，未来组合仍按实际集合重绑。审查只用只读 stdlib AST、JSON、文本、整数和本机元数据；旧文书、源码和 index 维持原状。本轮没有编译或执行目标、测试/SQL/网络/现场运行。

唯一新件为本报告，自身 SHA 外报。以下为首次正文字节前空 FD 的实际状态。

```json
{
  "before_ANYbody": {
    "ctime_ns": 1795385649452557009,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106489165,
    "mode": 33152,
    "mtime_ns": 1795385649452161465,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795385649452416841,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106489165,
    "mode": 33152,
    "mtime_ns": 1795385649452161465,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_fchflags64_calls": 1,
  "native_fchflags64_rc": 0,
  "prior_durable_intent": false,
  "recorded_UTC": "2026-11-22T22:14:09.452691+00:00",
  "retrospective": true
}
```
