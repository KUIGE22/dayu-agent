# S3a 定点修复契约 v1

状态：Root草案，待独立双审，不授权写代码。计划v3与已接受contract v2继续适用。接受本补充后才派发修复。

## 所有权与异常

- 获取状态、raw fd→FileIO→TextIO、已知持锁状态、handle grant各有唯一强owner；出生后立即登记，不等失败才补存。引用增加与handle构造/交付可回退。调用方未收到handle不得留下有效SH引用。不得用return前handed_off=True跳过尚可能失败的交付代码。
- 保护覆盖普通错误首个捕获/分类点收到一次CancelledError、KeyboardInterrupt、SystemExit、GeneratorExit，以及既定成功交付边界。只要求可控单次故障；不要求无限连续中断、SIGKILL或任意多个字节码点的总原子性。
- 首获取失败：仅已知取得才unlock，随后close，最后idle/poison+notify，用实际嵌套finally。未知获取不猜unlock。全部确认清理成功可idle/retry；任一结果未知则poison、强owner保留、新SH/EX有界拒绝。OS I/O不持registry/Condition mutex。
- 最后release同样嵌套finally；仅确认正常release才标记成功幂等。失败release再调用固定poisoned错误，不重试OS cleanup，不删除batch owner slot。
- 全部cleanup错误按顺序折叠：已有控制流保留原实例；普通原错误遇首个清理控制流提升它；后续控制流不得替换已有控制流。GeneratorExit同属控制流。note仅固定安全文本。
- begin的SH、UUID、ticker、staging、token map和实际交付均在完整失败保护内。commit/rollback/auto的local cleanup→ticker→schema用真实嵌套finally；日志、异常捕获/合并失败不能阻断后续cleanup。不扩大旧Any/callback seam。

## fork进程准入（明确新增限制）

- manager/handle/core已持batch属于创建进程。模块被fork继承后，子进程内新acquire、ensure supported、旧handle enter/release、继承core的begin/commit/rollback/auto入口，必须在接触继承registry mutex、Condition、handle mutex、OS fd或业务metadata前固定安全WorkspaceFenceError拒绝。纯无副作用constructor(False)允许。
- 原进程不受影响；spawn/exec新导入进程获得自己身份，正常SH/EX保留。子进程不能unlock/close父继承fd。不注册at_fork清理，不在子进程重置registry，不建跨进程owner框架。
- 轻量模块/owner PID检查先于任何可能继承为锁住状态的Python锁，固定消息区分此边界。README据实写fork后继续使用已导入manager的Fins writer未激活，不声称已支持。
- POSIX正常独立进程与线程共享范围保持。业务段内部自行fork后绕过仓储入口写文件不在合同模型内。

## 必须证据

1. 单次获取捕获中断、失败/成功交付、已有SH构造失败、unlock/close错误、重复failed release、全部错误序列控制流优先级；真实fd/stream、异常is原实例、waiter有界终止、新独立进程EX判定。覆盖四种控制流，不用纯mock代替真实OS锁。
2. begin UUID普通/控制流；local/S3/standalone commit/rollback/auto业务错误、取消、local/ticker/schema cleanup失败及日志失败。实际ticker release内部探测EX仍忙，schema最后结束；未知schema保留slot并拒绝重试。首RMW读已持SH；EX拒绝时全部业务metadata树不变。
3. 真实owned fork：父SH；子acquire、handle enter/release、继承core终结均固定拒绝，有界退出；子拒绝未解除父SH，第三fresh exec在父SH期间EX忙，父正常release后EX成功。至少一次其他线程持父registry/owner mutex时，子PID拒绝仍有界，避免inherited mutex死锁。只回收测试owned PID。
4. 原37模块一次fresh nonappend run，八整生产模块combined>=80%；exact12文件pyright0；新增/改动函数中文三段与真实参数。修复反例在冻结旧候选红、新候选绿；旧验证用tmp overlay，禁止覆盖工作区源码。

## 写入与审查边界

只修改fence、infra、新lifecycle tests、旧batch recovery被修改测试的文档及明确命名新实施记录。其他mixin/file_lock保持冻结；确需改先报缺口。旧writer lease dirty、S1/S2、README、controller、index和未列生产/测试禁止作者写。Root测试绿后同步README与checkpoint，A/B纠正审查open H/M/L=0/0/0才接受。不启动S3b。具体allowlist与pins由Root正式handoff固定。
