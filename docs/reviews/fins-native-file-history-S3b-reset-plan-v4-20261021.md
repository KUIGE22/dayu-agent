# S3b-R：init reset 保留 Fins 历史与常驻锁的实施计划 v4

状态：Root 候选计划，待独立 A/B planreview；不得据本草案开始实施。用户已要求 Root 负责规划和审核并自治推进，本计划无需再次请求授权。源码作者仍必须等待 accepted plan commit 和正式 handoff。

## 1. 目标、动机与父阶段保真

业务目标保持不可变数据→研究评估→确定性提案→模拟账本→收益风险成本→人工决策，shadow-only。S3a 已于 `42778e2fb3acd7212fa8cfcec730f788fcdf4acb` 本地接受，1090 项 fresh 回归、精确12类型及八模块覆盖率达标，A/B/Root 0/0/0。

直接缺陷：`init.py643-730` 当前对 `.dayu` 整目录 rmtree；`:1916-1936` reset 先于 migration plugin。Fins immutable policy/record/operation owner 位于 `.dayu/fins_history`，writer lease 的已打开 fd 指向 `.dayu/fins_writer.lock`。只在后续 plugin 取 EX 不能保护之前的 reset；删除并重建 lock inode 可使新旧 writer 同时认为自己独占。必须在 native wiring 前修复。

S3b 父范围完整保留，提出以下可独立验收的叶片顺序；完成 R 不代表父阶段接受：

| 叶片 | 全部保留的交付 | 前置与状态 |
| --- | --- | --- |
| S3b-R（当前） | init reset 的 history/lock 原位保留、schema EX 预检及真实行为证明 | S3a 已接受；仅本叶片进入计划审查 |
| S3b-M | source/processed/rejected 严格 native refs、全部转换/builders 保留、null-only 幂等 init migration | R 后另行精确合同与双审，不由本作者提前实现 |
| S3b-P | 单一 snapshot metadata owner、明确 typed publication/reuse、body inventory 与 reader/match/cleanup 路由 | 保留已定位的 owner/reader/inventory 及 financials 合成/收缩问题，另行合同双审 |

S3b-M 必须包含 `Processed files:list[str]` 与精确 `file_history` keyset；S3b-P 不能将控制元数据当自身 body target。原始十 shape 的完整递归范围仍保留在独立新规则草案；来源缺失不变更其范围，不是本文件 schema 的前置。

## 2. 冻结身份与文件所有权

基线为上述 HEAD，分支 `codex/fact-promotion-auth`。输入以 `fins-native-file-history-S3b-R-input-freeze-v2-20261021.json` 为准（SHA `f982b18389a366f073c12727accdf0d6c5c3a2dfce0eb22ab4bf663dafb0fd3c`）；包括父 preflight、AGENTS、当前源码/测试和 Root 维护的 HEAD/working before 副本。实施 handoff 将再钉 controller 与 accepted plan commit。

单个作者只允许以下代码/测试增量：

- 新增 `dayu/cli/fins_state_reset.py`。
- 修改 `dayu/cli/commands/init.py`：仅 reset 调度、准确提示和指定错误处理，保持其他命令/provider/config/import 流程。
- 新增 `tests/cli/test_fins_state_reset.py`。
- 修改 `tests/cli/test_init_command.py`：reset 行为断言、新增局部隔离用例/fixture，以及下节明确的全模块 owned-home 安全 fixture；不改其他模型/初始化语义。
- 修改 `tests/cli/test_init_workspace_lock.py`：验证既有 advisory 顺序与 Fins EX 范围。

Root 在真实验证绿后修改根 `README.md` 的 reset 示例/说明（当前191、237、238附近）与 `tests/README.md` 对应运行约定，并维护 docs/controller/index/本地提交。根 README 当前 working==HEAD；tests README 原 dirty 前缀必须保留，index 只含 HEAD+Root 本片追加。

只读禁止改：S1/S2/S3a 源码/测试、writer_lease.py（既有 dirty）、migration runner/plugins、其它 pipeline/model、conftest、其他50个原 tracked dirty 和原 untracked。S3b-M plugin 与其测试在 R 期间必须继续缺席。遇必要范围外修改先报 Root，不自行扩张。

## 3. 最小公共接口与依赖

新增 helper 模块仅直接依赖标准库和 `dayu.fins.storage.workspace_migration_fence` 既有公开 EX API/异常，不直接导入或调用 core/factory、recovery、WriterLease 或 provider。已有 Fins/storage initializer 经 tools/storage/S3 形成传递声明依赖，保持只读，不声称没有传递 import。

为避免普通 init 扩入这个已存在的宽包初始化链，init.py 不新增模块级 helper/fence import；仅在 run_init_command 的 if reset 临界段内局部导入 FinsStateResetError/WorkspaceFenceError 以捕获指定错误，在 _reset_workspace_init_targets 内局部导入 clear_resettable_dayu_state。这是有具体依赖成本证据的 lazy import 理由，不引入兼容 wrapper/re-export。helper 自身模块级导入公开 fence API。新增干净子进程只 import CLI init，检查 Fins module 不因本片新 import 被加载；不执行 init/reset/provider。

固定接口：

- `FinsStateResetErrorCode(str, Enum)` 仅 `UNSAFE_STATE_ROOT="unsafe_state_root"`、`RECOVERY_REQUIRED="recovery_required"`。
- `FinsStateResetError(RuntimeError)`：`__init__(code:FinsStateResetErrorCode)->None`，拒非该 enum，固定消息 `fins_reset:<code.value>`，readonly `code` property；不接受 message/path/payload。
- `clear_resettable_dayu_state(*, workspace_root:Path)->bool`：workspace 已存在；只清理其 `.dayu` 允许项，返回是否实际删除至少一个允许直接子项。不得创建 workspace/.dayu，不处理 config/assets。缺 `.dayu` 返回 False。

使用模块常量表达 `.dayu`、保留名集合 `fins_history/fins_writer.lock/fins_writer.json`、恢复根 `repo_batches/repo_backups/remote_ops` 与固定消息。它们是已核对的物理布局契约，不从 private infra/core 导入，不引入新通用目录/锁框架。

私有模块级辅助函数可做 lstat、恢复目录预检、单子项删除；签名必须窄且闭合，不传 callback/context bag/任意 payload。helper 只为保留项读取 nofollow 身份元数据，不验证历史内容，也不将“保留”解释为其格式有效。

## 4. 锁顺序、预检与删除算法

1. `run_init_command` 既有 reset 交互确认仍在 init advisory lock 外。取消时零 reset/copy/migration。随后原 advisory lock 独占完整 reset→copy→migration 流程。
2. `_reset_workspace_init_targets` 首先调用上述 helper；helper 先 canonicalize workspace，再进入 `with acquire_workspace_exclusive_fence(canonical_root)`，EX 非阻塞。第一次读取 `.dayu`/恢复状态必须在 EX 之后。EX 失败，`.dayu/config/assets` 目标全部零删除；仅根 schema lock 的正常建立允许发生。
3. EX 内用 lstat 检查 `.dayu`：不存在为 False；symlink（含dangling）、普通/特殊文件均抛 UNSAFE_STATE_ROOT；只有实际目录允许继续。保留根目录本身，绝不 rmtree/rename/recreate 它。
4. 在删除任何一个子项之前检查全部三个恢复根：不存在允许；存在则必须是非 symlink 实目录且为空。非目录/symlink/非空均抛 RECOVERY_REQUIRED；不可解析内容后猜终态。PermissionError/其它 OSError 原样抛，仍然零目标删除。不执行 recovery，不访问 provider。
5. EX 内在任何删除之前完整枚举并按名称排序 `.dayu` 直接子项，完成以下有界命名空间预检：
   - 名称 casefold() 命中三个 ASCII 保留名但不等于精确名称，抛 UNSAFE_STATE_ROOT。此保守拒绝适用于所有 FS；casefold 不充当物理身份 oracle。
   - 用 nofollow lstat 读取三个 canonical 保留路径；缺席允许，其它 OSError 原样传播。任意保留路径为 symlink（含 dangling）立即 UNSAFE_STATE_ROOT，整次零目标删除，不读取链接内容或跟随 target。保留项通过此检查后记录 (st_dev, st_ino)。对所有已枚举非精确保留名子项完成 nofollow lstat 与上述身份比较；任意同身份项（含物理大小写/Unicode别名、普通hardlink）整次 UNSAFE_STATE_ROOT。此处安全误拒可接受，不用磁盘 Unicode 表猜测命名空间。
   - 上述完整名称/身份预检及全部恢复根预检均成功后，才开始任何 `.dayu/config/assets` 删除。预检异常保证目标零删除；不允许一边检查一边删除。
   - 保留名仅允许上述 nofollow 元数据读取，不 open/readlink/读取内容、traverse target、重写/rename/link/unlink。禁止用 Path.samefile/stat/resolve 替代保留项的 lstat。保留 root/目录项及实际 inode，缺项不伪造。普通子项 symlink 仅 unlink 链；普通目录 rmtree；其余文件/特殊条目 unlink，没有 ignore_errors，不吞失败。预检与删除间恶意外部 namespace 改写仍在既定非目标之外。
6. helper 正常退出 EX 之后 caller 才按既有顺序删除 config/assets，再 copy，最后调用原 migration dispatcher。Fins plugin 在未来 M 另取自己的 EX；不得 EX 嵌套、EX 内取 SH/core/factory/recovery/ticker/WriterLease。
7. 删除或控制流失败时停止后续动作，with 保证既有 fence 清理；已有最早控制流实例按 S3a 契约保持。未知 release 沿现有 poison/error 传播。已删除的非保留子项不回滚；任何删除失败不称事务成功，不继续 config/assets/copy/migration。partial failure 不改变保留项。

`_reset_workspace_init_targets(base_dir:Path)->tuple[Path,...]` 保留签名但文档明确返回“本次实际清理的目标路径”：helper 返回 True 时包含 `.dayu` 路径（其根仍在）；config/assets 实际删除才加入。普通删除 helper 不再收到 `.dayu`。不得靠 generic 删除 callback 或把全部 init 临界区放进 Fins EX 来规避设计。

## 5. CLI 结果与部署限制

确认文案与成功/no-op 文案必须说明 `.dayu` 为清理而非整目录删除，Fins history/writer lock 保留；不输出“整个 .dayu 已删除”。Root README 同步当前真实语义。

reset 段内部对 `FinsStateResetError` 与既有 `WorkspaceFenceError` 输出固定安全错误（包含固定 error/code 字符串即可）并返回1；不回显 raw 文件内容。若错误发生于 with 清理也必须失败，不能继续 provider prompt。advisory lock 由既有最外层 finally 释放。其它 OSError/控制流按当前失败传播方式处理，不能 broad except 后继续。

本叶片沿 accepted S3a 的 macOS/Linux POSIX 部署边界。Windows/其他不支持平台的 reset 在 schema EX 准入时拒绝，三个目标不删除；普通非 reset init 不因 R 改变。文档明确此限制；真实 Windows 安全激活仍由 Root 的 `WORKSPACE_FENCE_WINDOWS_SECURE_ACTIVATION` 后续工作承担，不能用 fake 后端声称 Windows 已支持。

只证明遵守 fence 的新 writer。部署先停止不遵守协议的旧 writer，任意外部文件写者/恶意 TOCTOU 不在 advisory fence 模型内。不得以此新增任意字节码原子性或整 workspace 事务承诺。

## 6. Hermetic 测试约定（执行前必须落实）

当前真实链：test_init_command→run_init_command→runner→migrate_platform_jobs，可受 ambient production 配置影响。代码已核 `_read_bool_env` 仅允许非空真值1/true/yes/on；关闭应移除/设空 ENABLED 与 USE_IN_MEMORY，不能填字符串false。

全部本叶片 pytest/子探针/pyright 由自有 `workspace/tmp/` runner 在子进程中运行，环境从明确非secret allowlist新建，不复制整个 os.environ：固定 PATH 为本repo .venv/bin、已验证现有 Node 父目录 /Users/wsk/.hermes/node/bin、/usr/bin、/bin、/usr/sbin、/sbin；`LC_ALL=C`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`、`DEVELOPER_DIR=/Library/Developer/CommandLineTools`、`DAYU_PLATFORM_PROFILE=development`，本次独占 COVERAGE_FILE。ENABLED/USE_IN_MEMORY/所有 DSN、auth/provider/proxy 配置缺席。不得读取用户当前这些变量值，不覆盖/重定义 HOME/home/CODEX_HOME。子探针只传 owned workspace 绝对路径和静态代码。

原 CLI import 层静态盘点未见实际 engine connect/用户.env读取/网络调用。新增 Fins 包初始化链 71 个本地显式 import 文件另有冻结库存 S3b-R-import-inventory-v1，Root 全部重核 hash；该库存是有限静态证据，允许既有传递声明 import、轻量锁/PID初始化，不证明第三方/动态任意深层无副作用。新路径不得实例化 core/factory/provider 或通过 import 激活仓储；运行 probe 在明确环境/owned路径内只执行所需 import，发现用户配置/连接需求即停止。平台 disabled 时 legacy本地 run.json/SQLite/conversation migration仍可在 owned tmp 内执行。

在整个 tests/cli/test_init_command.py 新增 function-scope autouse **仅 owned-home fixture**：用 tmp_path_factory.mktemp 在 pytest 自有临时空间分配独立 home，将 Path.home 替换为返回该路径的无参数可调用（例如绑定 owned_home.absolute），不改 HOME/home/CODEX_HOME 环境。依据既有失败路径 test_custom_openai_invalid_catalog_json_returns_1 会先真实 _persist_env_var(provider selection)，所以只有新 reset 用例隔离不够。该 fixture 不 stub 任何迁移、provider 或持久化函数；保留原有 shell profile/persist 真实逻辑在 owned home 下运行，不制造假绿。既有更窄测试可覆盖 Path.home 到自身另一个 owned tmp。fixture 自身完整类型/中文三段，新增一个实际持久化回归用例证明写到 owned profile。锁测试已有在 provider selection 前终止，不新增普通路径持久化。全部完整三模块pytest执行之前必须落实此fixture。

新增 reset集成用例的函数级/明确fixture替换 `apply_all_workspace_migrations(*,base_dir:Path,config_dir:Path)->None` 为 typed记录器，provider selection在到达后立即受控终止或以既有stub收口，prewarm/环境持久化/HF探测局部替换，Path.home在该用例指向owned临时目录。不得新增全模块 autouse no-op migration stub，也不跳过原 provider/config测试。原测试中既有实际本地migration路径保持；无当前测试依赖真实PG迁移结果。任何需要读用户配置/建外部连接/执行真实workspace reset的迹象均停止并报 Root。

共享 symlink mark 复用 `tests.conftest.requires_symlink`；无conftest业务fixture依赖时下方 --noconftest 仅禁止自动加载，不能绕过必需fixture。新函数/测试完整类型及中文 Args/Returns/Raises；不新增 Any/object/cast/typeignore，不扩老 seam。

## 7. 必须行为矩阵

- owned真实独立进程持 SH：直接 helper 和 public init reset 固定失败、`.dayu/config/assets` 全树bytes/inode与目标是否存在不变；EX不得用mock flock替代。当前进程 SH→EX 同样非阻塞拒绝。
- 成功reset：含history(policy/record/operation opaque测试bytes)、writer lock/info、普通状态子项、config/assets。history路径/bytes/inode、writer lock实际打开fd inode、info不变；`.dayu`根inode不变，普通状态/config/assets被清理重建。
- 真实闲置 acquire_writer_lease（无活动schema SH）期间 reset 可成功且保留inode；独立进程仍不能拿第二lease，父正常release后新fresh进程可取得。writer_lease.py只读，原dirty不接受/不改。
- 三恢复根逐个覆盖非空、文件、symlink与空目录/缺席；坏`.dayu`根覆盖symlink/dangling/file，均在任何目标删除前拒绝。普通marker不阻止reset，不读历史正文；外部symlink target bytes保持。
- 三保留名的大小写变体在所有 FS 上均零目标删除。在 owned 目录探测真实大小写解析；大小写不敏感时，预先创建变体 lock 再实际获取闲置 WriterLease，reset 必须拒绝、原 inode/bytes 保持、独立进程仍不能拿第二 lease，release 后 fresh 进程可取得；history 变体同样拒绝。case-sensitive 宿主明确分开物理 alias 证明，不以字符串 mock 冒充。
- Unicode长s变体 finſ_writer.lock / finſ_hiſtory 在真实 owned 卷能解析 canonical 同inode时，重复实际 idle lease→reset拒绝→竞争者仍拒绝→release后取得的物理oracle；不支持该别名的卷明确区分。另以不靠字符串折叠的普通hardlink证明物理身份预检在全部删除前拒绝，并注入canonical/child lstat OSError验证零删除。
- 三个精确保留名任意 symlink（含 dangling）在 nofollow lstat 后整次拒绝，全部目标零删除；不读链接或target。实际 idle WriterLease 经 fins_writer.lock -> ordinary.lock 锁住目标期间，helper/public reset拒绝，root/link/target inode和bytes保持，独立竞争者仍拒绝，release后取得；history symlink同样拒绝。普通子项symlink仍只删链不碰target。
- 初次无`.dayu`、只有保留项、空root、重复reset：bool与清理目标/report准确，不凭空创建保留项；未来Fins migration的独立EX可在reset后正常取得。
- advisory忙和交互取消：零helper/copy/migration；EX只覆盖预检/`.dayu`处理，config/assets copy和migration recorder内部freshEX可成功；无需把非Fins操作纳入schema锁。
- 首个删除 OSError、一次控制流（CancelledError/KI/SystemExit/GeneratorExit）及中途删除失败：原实例/失败可见、保留项不变、未执行后续config/assets/copy/migration、正常清理后freshEX可取得。只在本次owned操作注入；不扩大S3a有限模型。
- mock unsupported平台固定拒绝且目标树零删除，明确仅模拟准入，非Windows实机保证。import mode/overwrite/provider流程原测试保持。

## 8. 精确验证与交付门

实施作者先按新增矩阵定点验证和types/style；冻结后由 Root 执行下列完整范围一次fresh nonappend，避免无具体风险的重复全量测试。实际失败才定点修复后重新完成相应门。

pytest argv（由上节runner构造；报告路径为该runner唯一新owned目录）：

```text
.venv/bin/python -m pytest tests/cli/test_fins_state_reset.py tests/cli/test_init_command.py tests/cli/test_init_workspace_lock.py --noconftest -q -o addopts= -p no:cacheprovider --cov=dayu/cli/ --cov-config=/dev/null --cov-branch --cov-report=json:<OWNED>/coverage.json --junitxml=<OWNED>/pytest.xml
```

精确5文件类型：

```text
.venv/bin/pyright --pythonpath .venv/bin/python dayu/cli/fins_state_reset.py dayu/cli/commands/init.py tests/cli/test_fins_state_reset.py tests/cli/test_init_command.py tests/cli/test_init_workspace_lock.py
```

两个完整production模块逐个 combined=(covered_lines+covered_branches)/(num_statements+num_branches)>=80，不用目录平均/改动行覆盖替代，不新增exclusions、不降低阈值；既有default排除据实记录。COVERAGE_FILE独占且原默认.coverage保持。Black/Ruff检查新增模块和新测试；改动既有函数保持风格，不为style批量格式化无关代码。静态新增/修改函数注解及中文三段/实际参数必核；exact5内实际类型问题须闭合，范围外缺口交回Root。

README由Root真实绿后同步；源码/测试冻结、author implementation artifact、Root原始pytest/type/coverage evidence+README增量组成finalscope；A/B独立deepreview及Root裁决必须open H/M/L=0/0/0。仅精确本片增量创建本地accepted commit，不push/PR/merge，不stagecontroller/其它dirty。S3a代码未变，复用其已接受行为证据；不无因再跑37模块慢矩阵。

实施报告必须记录：plan SHA/accepted commit、当前allowed source/test SHA、逐项已实现/未实现、真实commands/results（作者与Root分开）、docs decision、残余风险owner/destination、停止/等待review状态。作者禁止自判accepted或进入M/P；Root维护控制状态。

## 9. 残余、停止与完成条件

- 本叶片完成：真实矩阵、两module覆盖、精确types、README、独立双审、localcheckpoint全齐。父S3b-M/P仍OPEN；native wiring/S4/S5与业务闭环仍OPEN。
- `CLI_RESET_RUNTIME_LOCK_AUDIT`：非Fins interactive/conversation常驻锁有既有reset inode风险，Root持有独立后续work unit；当前只保留Fins三名，不假称所有运行时均可在线reset。README沿既有reset需停止正在使用workspace的CLI运行时语境，不新增伪保证。
- Windows secure activation：Root指定后续work unit；R公开说明不支持reset的边界。
- 原50dirty/原untracked、十shape来源缺失、88表owner及SQL/nativePG链不因R接受。
- 实施中发现必须范围外改动、身份/prefix/requiredabsence drift、必须真实credentials/provider/DB、或新契约选项未闭合：停止该dependent动作报告具体缺口；Root依据现有授权修订合同并复审，不向用户重复请求已有授权。

## 10. v2 修订

增加保留名称大小写变体的删除前拒绝及实际 inode 验证；明确普通 CLI 的新 Fins import 仅 reset 路径延迟执行并冻结有限静态链；修正工具 PATH 的现有 Node 位置。v2 仍为候选；复核通过及 accepted plan commit 后才能实施。source/test 未改。

## 11. v3 修订

Root owned 物理 probe 确认 U+017F 长s路径与 ASCII canonical 同inode，而 lower() 不命中。删除前新增有界 nofollow lstat身份比较，casefold仅作保守文字拒绝，补齐保留symlink元数据许可和hardlink/OSError验证。所有 source/test仍未改；v3接受必须最终独立复核与本地plan commit。

## 12. v3 测试安全补充

既有完整 CLI 模块包含未 stub 持久化的失败路径；仅新 reset 用例的 home 隔离不足。将整个 test_init_command.py 的 Path.home 固定到每例 owned home，保留真实持久化和原本地migration逻辑；此为执行前必需的受影响测试fixture，不修改全局conftest或产品持久化规则。

## 13. v4 修订

保护名symlink可能指向待删普通项，保留链接inode不足以保留实际writer锁。三个canonical保留名任意symlink（包括dangling）在现有nofollow预检中UNSAFE_STATE_ROOT，整次零删除；只读元数据、不follow/解析target、无需改WriterLease。补真实idlelease物理验证。v4接受后才可实施。
