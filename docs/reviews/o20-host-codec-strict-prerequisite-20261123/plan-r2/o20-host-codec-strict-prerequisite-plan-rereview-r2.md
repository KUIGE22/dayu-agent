# O20 Host codec strict 前置计划独立复审 R2

独立复审时间 2026-11-22T19:26:52.982635+00:00。

## 结论与 finding 状态

**pass，open H/M/L = 0/0/0。** 结论限 M-O20-PREQ-01 的文书复审与本次修订的范围。四个既存内嵌脚本现有求证到绑定、发生点和双向静态验收。计划接受和发出实施许可由 Root 决定。

### M-O20-PREQ-01-已修复-[中]-四个内嵌脚本的 inner qualified MAP/KEEP 已冻结

原 R1 标题为「M-O20-PREQ-01-未修复-[中]-四个嵌入脚本未冻结inner qualified MAP/KEEP，且它们不经过本门compiler或业务执行」。原审查当时为 fail、open 0/1/0，Root 后续接受该 finding 并限定修正文书。冻结原审保持原题和原裁决。R2 已提供并通过下列独立核对，故该 finding 在本复审状态为已修复。没有新证据支持额外 H/M/L。

## 冻结输入与文书依赖

Q 为本报告所在 qa 的上一级目录。计划工件均在 Q/qa/o20-host-codec-strict-prerequisite-plan-r1。

|审阅输入|SHA-256|
|---|---|
|原独审 o20-host-codec-strict-prerequisite-plan-review-r1.md|b65791e8a2b874705be65e32ba0c6051d471f26a75270df79ed1e2bd80c90bc5|
|Root 文书修正 GO|f92f31a0d3be04348730ac9c32d842321baef868c66a891f475dccca88ed55a5|
|R1 plan.md|aee26c1ad0ff005d16083a46937e920b2255368b8a60b61ac61865240a5295df|
|R1 inputs.json|c46b2f60223f83a4539d95ad6ccd4c9a0b5c53eb428d3c2b9b98ff5c7102df90|
|R1 symbol-map.json|e4d5fd51c1326b44260fb43368c144ee4aaf0ea5d8a06123b9aa0bd257461d70|
|R2 symbol-map-r2.json|aba5264e1fc6382dd806506ff8d1432e3c891f1a88f558e20e639ff56944e8f6|
|R2 inputs-r2.json|d0f973b29907a32245f9604af11d893b68eaeb91c0684b04bd8687adf55e7cb3|
|R2 plan-r2.md|5a0be34cc66e360f756960150f6e87323fea5ff999319afc0b31f9f9b2908a98|
|R2 fix-r2.md|66f85a9b1ac0b0f6d59f5481370ee5579543373b62f1577e9c94c6d004cf1c63|
|Root 完整 15 站点澄清|caee9f8001371f83d342c9886747e5fc866728643b7a212f284de848c2706b22|

以两个同时独立持有的 NOFOLLOW FD 核读上述 10 件、R1 inputs 的 3 件既存 control、38 源，共 51 个唯一对象。验证完整字节、fullstat9、flags、SHA 和 named/held 前后相等，并按各引用记录比对。两代 38 源 pins 逐项一致。另核工作树 AGENTS.md 对应 a23286913c328e1041659a8bc58c49345a23cec89ab78127123228a532f9296e。原映射与审查文件按冻结现状使用。

R2 map 引用已封的 R1 map、原独审、修正 GO 和四 body 的原源 pins。R2 inputs 引用已封 R2 map 和既存原件，R2 plan 引用已封 R2 inputs/map，R2 fix 引用已封 R2 plan/inputs/map。后来封存的 Root 澄清只指向当时已封的原 map 和 R2 plan。R2 map 418773B 是原 3057929B map 的有限增量。以独立 canonical JSON 复算原 mapping、source_allowlist38、audit65、reflection_and_slots、typefix_decisions、mutable_globals_exact_references 六子字段摘要，全部与 R2 引用相等。373 双向 qualified 名字、38 源、65 决策中的 8 MAP/57 KEEP、511 外层 reflection、26 类型诊断及既定处理维持原范围。

R1 和 R2 摘要的「14 outer 站点」为计数笔误。实际原表是 4 个内嵌 body 加 11 个命名 patch/lookup，合计 15。Root 文件 controller-O20-prerequisite-literal15-count-clarification.json 的 file/line/kind/text SHA 列表与原表 15 行顺序和内容逐项相等。实施使用全表，包含 first_admin_preimage.py:1096 的 N245。R2 是原四行内嵌内容的细化，澄清属于原 scope，实施交接须绑定它。

## 四个脚本的独立静态核对

从原源 AST 的 Constant 抽取解码正文，从 tokenize 取原物理 STRING token，分别计算 UTF-8 SHA，和原 R1 站点以及 R2 精确坐标核对。下表计数按各 AST 全量遍历，括号内为原映射＋既定 global＋KEEP。

|原源及 literal 行|正文 SHA-256|物理 token SHA-256|标识符|Constant / Call / import alias|
|---|---|---|---:|---:|
|receipt_history_owner.py:100|571d63463170b2370d8d15034e403ec8b2621ec6807fdd9ac765e37567978483|633abe53197806c6fc4187fbfef1fa62db47558245d4da62cc64994cd1a4cc48|57（3＋1＋53）|13 / 14 / 7|
|receipt_history_owner.py:1642|aa086c3b2e57befe683996ab374b6523e1d187c7ae61d1201439be997c272de2|c4cde0a9f4b53a88ac011702fa3c8253f8be6dd42befc1b5d380d6938a403a4b|70（1＋0＋69）|10 / 11 / 6|
|send_intent_commit_capture.py:61|e13e6fdce79c02a1b0d13991bb1c31537e23e917e10ebc06b3293735b9d6abe6|d9fbd078d87d4c75e80d163330d8090c72c18ae780fd787d80031fd75e7bb078|94（3＋0＋91）|15 / 26 / 8|
|send_intent_commit_capture.py:469|f1dff929793bf56e80fe63081f0b5ba84b55ee4f2a9c4383579c8e8a7884facc|7413e7a10fce11933c74054f475a27643b1b4dc2a1baae78f2c8176a3586a451|80（7＋0＋73）|5 / 20 / 10|

逐项复核 301 个标识符、43 个 Constant、71 个 Call 和 31 个 import alias 的 occurrence 清单。核对 AST kind、字段、相应 context、inner/physical UTF-8 坐标、ast.Constant 内容、导入项及 Call 参数与关键字，14 个原映射的 exact_changes 与 R1 的绑定行一致。映射证据及反例：

- EH100。按 import alias 确定 host 为 handlers，N269 定位 inner 13，N192 定位 inner 17 和 27。inner 22 的 host._HISTORY_POISONED 定义于 handlers:7263，旧表 mutable_globals_exact_references 已列原源 121。该项沿既定 typefix 改 history_poisoned，373 计数不增。两个 _hold 调用和 _history_close_cursor_v1 的 Store 指派仍 KEEP。
- EH1642。由 handlers:7469 的 contextmanager 及 7471 的 Iterator 返回、7199 的字段注解，inner 18 的 held._inspector 落 N175，改 inspector。inspector._proc/_input/_notify 分别取自 _receipt_history_files.py:382/383/384 自有字段。类名前缀可随原类映射演进，这些字段的拼写和使用均 KEEP。held.recheck 与 inspector.bind_segments 也保留自己的归属。
- ES61。内层第 12/13/14 行的 N241/N168/N088 按 broker、contract 实际 import 绑定。捕获结果由 handlers:8652 返回注解和结果类中 no_io、send 字段，再沿 raw_wrapper 注解证成其 KEEP。ES61 inner 13 的 **o 仍来自原 ticket JSON。父测试 capture.py:257–262 的 asdict 字段和 6 个 bytes 键与 handlers:8282–8293 的 12 公共字段逐项对应。未发现 373 中另有重命名该类自身字段的行。inner 22 两处 getattr 仍取 sys.modules 对项的 __file__/__path__ 元数据。
- ES469。第 12/14/15/16/16/17/18 行精确对应 N088/N338/N339/N342/N296/N289/N340。first._writer 来自 first_admin_preimage.py:366 并返回 WriterRecordV1，映射为该命名空间的 writer。历史 snapshot 字段另由 handlers:7204 的 N182 映射 writer_record，四 body 中没有其发生点，既有 writer property 保持。origin 来自 handlers:8370 的返回注解，第 19 行 asdict 序列化保持同一 12 公共 int/bytes 键和值表达式。第 20 行 commit 行文本的单个解码反斜杠对应外层第 488 行 UTF-8 列 42 起两个物理反斜杠。其物理 span 和字符串值保持。全四 body 的 setattr、slots、dataclasses.replace 都无 occurrence。

从实际定义源复核 16 项共享类字段或函数签名记录。独立以旧位置从右往左只在内存替换 15 个 Attribute token，同时构造直接修改相同 AST field 的对照，分别解析模拟外层物理文本和内层正文。两路候选整树一致，复算匹配 R2 四个原 AST 摘要和四个计划候选 AST 摘要。随后用实际新位置的 span 反向还原，四个正文、物理源文本与整树逐一回到原值。同一 exact qualified 绑定赋予原/候选同一逻辑身份后全 AST 一致。复审用独立归一标识验证整树等价，不以第三组归一摘要的具体序列化作接口。非目标 token、导入、构造、关键字、43 常量及 SQL/domain/error/JSON 表达式的保持也由整树和文本两路约束。各 MAP 位置已精确定位，发生点不按尾名决定。上述实绩为只读的内存解析和比对，将来必须对实际落盘候选重做。

## 时序与剩余证据

R2 新增要求与防止动态字符串改名遗漏直接对应。原计划的 E 阶段先在首个原源编辑前采 38＋V/VT 的 expanded40，P 保持缺席，超原 457 的任何新实际诊断立即停交 Root。最终 38＋V/VT/P 的 41 源须 strict 0 errors/0 warnings 和有限 Ruff 规则零，新 V/VT/P 逐源完整 line AND branch ≥80%，excluded0/skipped0。首错、UNKNOWN 和原失败原件的保留要求维持。精确绑定改名与已有纯验证复用继续沿原授权边界，没有兼容 alias/wrapper、压规则或为运行引入新 seam 的许可。

尚无 expanded40、最终 41、合法 pure import/构造、实际逐源 coverage、真实 373 caller 与四 body 的落盘等价证据。若真实纯构造受阻，按计划把证据交 Root。旧 A 的 457 错误继续 FAILED。Root 后续接受前置才可 supersede A，B 须以当时已接受的 41 源另行 GO 重绑为 43。G1/G2/G3、真实 Host、Clock、peer、原 F 和同批业务证据仍待其各自门。计划复审记录不授予上述实施或运行权限。本轮无其它待当前文书修正的 open question。

## 本轮动作和封存

仅以标准库读取文本、JSON、AST 和原生元数据。用于复审的临时逻辑仅在内存或命令输入中。只读核验时修正了默认 Python 3.9 无 alias 坐标以及一次按清单序而非位置序比较的检查条件，随后用 Python 3.11 按精确位置复核。没有运行 compiler、目标 import、内嵌脚本、测试、覆盖、SQL、Host、Clock、peer、VM 或网络。未写源码、Git index、旧文书或其它文件。仅新增本复审报告。

本报告的创建事实来自真时钟和本次新 FD 的实测。下列记录为回顾性质。持续持有新空文件 FD，核准 flags64 和 size0 后才写首个正文字节。正文写尽后改 0444、同步文件和实际父目录并关闭。关闭写 FD 后以两个同时独立打开的 NOFOLLOW FD 各完整读回字节、SHA、fullstat9、flags，核 named/held 前后相等。自身 SHA 由交付外报。


```json
{
  "before_ANYbody": {
    "ctime_ns": 1795375612983515838,
    "dev": 16777232,
    "flags": 64,
    "gid": 20,
    "ino": 106464880,
    "mode": 33152,
    "mtime_ns": 1795375612983120045,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "initial": {
    "ctime_ns": 1795375612983343629,
    "dev": 16777232,
    "flags": 0,
    "gid": 20,
    "ino": 106464880,
    "mode": 33152,
    "mtime_ns": 1795375612983120045,
    "nlink": 1,
    "size": 0,
    "uid": 501
  },
  "native_calls": 1,
  "native_errno_if_failure": null,
  "native_return": 0,
  "prior_durable_intent": false,
  "retrospective_only": true
}
```
