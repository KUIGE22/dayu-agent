# FINS_NATIVE_FILE_HISTORY S3a 实施契约补充 v2

状态：Root 修订，待独立双审，不授权实施。既有计划 v3 的目标/锁序/切片保持；本补充明确修订平台激活范围与 dry_run 锁入口，并补齐 API、空工作区启动和获取失败状态。

## 真源与范围

- 计划 v3 SHA256 `6d97bb821798f9c66c189dce68993d083d517b849c0b3bebbdcaf0c001f347ff`；9.1、S3a 为行为真源。
- 11 个已有文件与两个 required absence 由 control preparation `/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/fins-native-file-history-S3a-preparation-20261021.json` SHA256 `c9293d81a2f6097a71a303f42c180d4ef8eb4584ee2e550174e1d28c3f14d4fd` 精确列出。Root 开始写入前重新核 pin、branch/HEAD/index。仅原 allowlist，不写 S3b migration/metadata/native stage。
- 实施者只做本片；Root 负责 README 在测试后同步、最终审查和本地 checkpoint。原有 `test_writer_lease.py` 未提交内容需快照保留，只交本片增量。

## SA-01 固定窄接口

新增 `dayu/fins/storage/workspace_migration_fence.py`：

- 具体异常 `WorkspaceFenceError(RuntimeError)`，固定安全消息区分 busy / unsafe lock / poisoned owner；不含用户正文或凭据。底层不可恢复 I/O 可保留 cause，不输出额外内容。
- `ensure_workspace_fence_supported() -> None`：在任何需要写入的入口副作用之前验证下述实际平台准入。
- `acquire_workspace_shared_fence(workspace_root: Path) -> WorkspaceFenceHandle`。
- `acquire_workspace_exclusive_fence(workspace_root: Path) -> WorkspaceFenceHandle`，严格非阻塞。
- `WorkspaceFenceHandle.release() -> None`；`__enter__() -> WorkspaceFenceHandle`；`__exit__(exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None) -> None`。不接受任意 mode/callback/payload。句柄只由模块内部构造。正常重复 release 幂等；poisoned/release 不确定后再次 release 拒绝，不能自动猜解锁/重试。
- 私有每 canonical root 状态持 Condition/RLock、唯一 active stream、mode、SH refcount、acquiring/releasing/poisoned；module registry 强引用。注册表可以保留轻量 idle state 到进程退出，避免 waiters 持旧 state 与新 registry state 并存。每次有锁生命周期唯一实际 fd，所有 SH 层复用该 fd；不预先打开第二个竞争 fd。
- `dayu/file_lock.py` 新增具体 `acquire_shared_text_file_lock(stream: TextIO, *, blocking: bool, region_bytes: int = 1, lock_name: str) -> None`。POSIX protocol 增 LOCK_SH，flock SH 或 SH|NB。Windows 复用已有 EX byte-range 行为；已有 EX/release API 语义不变，不新增 cast/Any。

## SA-02 平台、路径与空工作区

- Root 显式修订原计划9.1的Windows Fins激活范围：本片当前部署支持macOS及可执行NOFOLLOW/current UID/0600检查的POSIX本地文件系统。Windows及缺少这些必要能力的平台，在writer/recovery（含dry_run）取得fence之前固定 `WorkspaceFenceError("workspace_schema_fence_unsupported")`，不访问业务metadata；constructor(create_directories=True)须在bootstrap mkdir之前拒绝。constructor(False)无副作用纯读装配允许。能力检查不靠getattr/Any，显式os.name/sys.platform支持分支。
- `dayu/file_lock.py` 的shared primitive在Windows仍完整复用既有EX backend并做typed fake测试；这只证明锁原语分支，不代表Fins secure opener或完整Windows runtime已支持。不得用Path.open+lstat的竞态替代安全NOFOLLOW，不引入新Win32 ACL桥接。
- 此为显式平台激活修订，不缩小local/S3/standalone三模式或十shape范围。Root负责后续独立单元 `WORKSPACE_FENCE_WINDOWS_SECURE_ACTIVATION`：具体Win32 no-reparse handle、当前owner/权限等价、安全stream接管、真实Windows oracle通过前禁止该平台Fins writer激活。当前macOS业务链不依赖其完成；任何最终交付均准确注明平台范围。

- 固定 `<workspace.resolve(strict=False)>/.dayu-fins-schema.lock`；锁文件不 unlink/replace。安全打开 O_NOFOLLOW/非阻塞、防最终链接；fstat regular/current UID/0600（拒绝不安全既有权限，不自动 chmod 任意旧文件），封装为现有 typed TextIO 后由同 owner 持有；支持现有平台常量需显式平台分支，不使用 getattr 逃避类型。失败不改业务文件。
- fence 函数自身要求 workspace 已是目录，不创建 workspace/父目录；可以首次创建固定安全锁文件，这是唯一 lock side effect。
- `_FsStorageInfra.__init__(create_directories=True)`：为保留既有全新路径构造行为，允许在取锁之前仅 `workspace_root.mkdir(parents=True, exist_ok=True)` 创建空工作区路径/缺失父目录；这不触及业务 metadata。随即取 SH，持 SH 才创建 portfolio/.dayu/repo_* 等业务目录。并发 bootstrap 者最终竞争同一个 canonical workspace lock。
- `create_directories=False` 构造本身无 mkdir、无 lock file 创建，也不取短 SH（此分支没有任何 metadata 读写）。允许不存在 root 的只读构造；首次真正 writer/recovery 入口必须先取 SH，root 不存在即失败，不悄悄创建。root 存在时 writer 可仅创建稳定锁文件，flag 仍只控制构造目录创建，不赋予无锁写权限。

## SA-03 状态与竞争

- 首 SH 注册 acquiring 状态后再执行底层 blocking SH；OS 阻塞时不占用全局 registry mutex。等待该 workspace 正在 acquiring/releasing 的同进程 SH 使用 Condition，不另开 fd。首个成功后 SH=1，后续同线程重入/不同线程共享只加引用。POSIX 不把所有 writer 改成全局 EX；Windows 只验底层shared primitive复用EX，不进入本Fins manager。
- EX 遇到本进程任意 active SH/EX、acquiring/releasing/poisoned 状态立刻失败；不得等待 SH 归零/升级。首 EX 对 OS 使用 NB。任何已持有本进程 EX 时新 SH 立即失败，包括同线程；EX 与 SH 未成功前不能回传有效 handle。
- 所有底层安全open/fstat/fdopen/flock/unlock/close都在已注册强owner状态下、但不持全局registry mutex和该workspace的Condition/RLock执行；只在短状态转换时拿Condition。否则别线程EX会卡在mutex而非立即拒绝。
- SH 可在别进程 EX 时阻塞等待；释放该 EX 不依赖本进程 SH 的任何资源，锁序仍 schema→recovery→ticker→native guard。正在 acquiring 的本地状态也让 EX fail-fast，不能持全局 mutex 阻塞其他 workspace。
- refcount>1 正常 release 只减一；最后 owner 负责 unlock→close，两者全部成功后才能宣称本地 owner 完成/置 idle。任一失败或控制流中断：原 stream 与 owner 强持有，状态 poisoned，拒本进程新 SH/EX；不伪降 ref、不自动重试。失败期间应遵循原控制流优先、固定安全 note；仍应尝试有意义的后续 cleanup，不能把普通错误替代原取消。
- poison 保证限于本进程 registry。unlock 已成功而 close 报错时，OS 锁可能已释放；文档和测试不得声称跨进程仍被锁住。此 workspace 的本进程须停止继续操作并重启/处理 I/O 故障；无自动恢复 API。

### SA-03a 首次获取退出表

每个workspace从idle由唯一acquirer登记acquiring后开始I/O；raw fd/stream由该state强持，直到成功handle已接管或确定cleanup完毕。所有异常路径均以实际try/finally保证执行一次cleanup及notify_all，不让处理primary异常时的单次控制流跳过资源关闭；不承诺任意递归多次取消。

| 出生/失败位置 | 本次处置 | 终态与等待者 |
| --- | --- | --- |
| open尚未产生fd的安全路径拒绝/普通错误/取消 | 无资源可释放，保持原错误或固定分类 | idle，notify_all，后续调用可重新尝试 |
| 已有raw fd/stream、尚未尝试OS锁，fstat/owner/mode/fdopen拒绝 | 只关闭本次唯一资源，不对未持有锁做伪unlock | close明确成功则idle，否则poison强持原slot；均notify_all |
| EX NB明确返回EAGAIN/EACCES且底层识别为锁竞争 | 已知未持锁，只close本次stream；向调用方报busy | cleanup确认后idle可新调用；失败poison；均notify_all |
| 阻塞SH、OS锁调用或成功状态记录时被一次控制流中断，持锁状态未知 | 不未经证明调用unlock；在唯一owner上尝试close终结该fd生命周期，保留原控制流；不能靠清空slot猜成功 | close确认则idle，close失败/未知poison强持；均notify_all |
| 已知OS锁成功，handle构造/交付前失败 | 按已知持锁owner正常执行unlock→close，保留原初始化异常和控制流优先 | 两步明确成功才idle，否则poison；均notify_all |
| 其他线程正在等待Condition时被取消 | 只退出自己的等待，不触碰首acquirer的mode/refcount/fd/phase | 首acquirer继续；其后按正常终态notify |

明确的OS锁成功只在acquire函数正常返回后登记；不要仅凭尝试标记假设已持锁。异常但close成功证明本次fd已终结，不是声称该异常系统调用必然没拿到锁。poison保留的stream对象即使其底层可能已关，也不得声称OS仍排他或重用其fd数字。所有notify在状态转换后、Condition保护内完成，避免lost wakeup；同workspace等待者收到poison应固定失败而不是继续等。EX NB竞争与open权限错误本身不能永久毒化workspace，只有cleanup未确认才poison。

## SA-04 实际接线

- infra 持有 `_active_batch_fence_handles: dict[str, WorkspaceFenceHandle]`。构造短 SH、计划精列五 mixin 的每个公开 RMW、三个 manifest upsert、ensure_batch_recovery 与 recover_orphan_batches(dry_run=False/True) 在首 metadata 读取/副作用之前显式 with；纯 getter不变。Root明确修订原9.1仅dry_run=False入口：现recover_orphan_batches即使dry_run=True仍会ensure dirs并创建recovery lock，因此两个分支都先SH；只新增fence，保持既有dry_run不改业务内容/远端对象语义，不把它误称零I/O纯读。允许未持锁 private helper 仅从这些已持锁入口抵达。
- begin_batch 在 ensure dirs/recovery/ticker 之前取得持久 SH。成功 token_id→handle 强持有后返回；失败先清理本次 staging/journal 证据并释放 ticker，再释放 schema handle。BaseException 取消也走 cleanup，不只捕获 Exception。成功返回不能释放 token SH。
- 普通/S3 commit、rollback 的所有 journal/remote/目录 cleanup 与 ticker release 均在 token SH 内；最外层 finally 最后才释放 token SH。中间 cleanup 报错也必须尝试 ticker/schema cleanup，原控制流身份优先。schema release 未确定成功不能删强持有 slot；正常释放后移除。未知 owner poison 保留句柄。
- auto-batch 遇 BaseException 时也应 rollback 自己创建的 token，并保持原异常身份及安全 notes，避免 token SH 因取消遗留。已有活动 token 属调用方，由调用方 commit/rollback 生命周期负责；不能在每个 operation 返回就释放它。
- 不借此改造业务字段、现有 remote state machine、getter、同 ticker 线程模型或 S3 writer lease。S3b 未来只调用 EX 接口，S3a 不修改 init/migration 文件。

## SA-05 验证与完成信号

- 新 lifecycle tests 放全部新 fence/file_lock 行为 oracle；测试新接口、同/跨线程共享、SH→EX/EX→SH 拒绝、不同 workspace 不相互阻塞、Windows shared primitive保守 EX、Fins Windows/unsupported before-sideeffect拒绝、symlink/UID/mode/非regular/root absent、constructor true/false bootstrap。
- 用真实独立子进程持 local/S3/standalone writer SH（S3 使用受控 fake backend），另进程 EX NB 失败，业务树全量 hash 不变；释放后 EX 成功。两个普通 POSIX SH 可并存；相同进程不同 repo/core 共用一个实际 fd。subprocess 不读任何生产配置/凭据。
- 实际 RMW 首读取在 SH 内；batch 跨 await/取消/commit/rollback 及每 cleanup 故障直到 ticker release；release unknown 永久本地拒新 owner，不能靠删除 registry 让测试通过。全新缺失目录与 create_directories=False 都测试。不要仅通过 mock 返回通过结果。
- 额外必测 acquiring退出表：独立子进程真实持EX，受控持SH竞争进程主线程被单次信号控制流中断，同时该进程另线程Condition等待，确认cleanup+唤醒；EX NB竞争后清理成功可再调用；acquiring期间本地EX有界拒绝；open/fstat/fdopen与close失败poison；waiter取消不破坏首owner。只对自有Popen/multiprocessing子进程发送信号，严格超时和finally回收。可以typed fake补fault格，但不能以fake替代实际OS竞争。
- 受影响 tests：new lifecycle + existing storage_batch_recovery/cross_process/writer_lease；为五 mixin/infra 全模块覆盖选择已有业务测试，只读可运行计划 allowlist 对应 tests，不可改清单外文件。可先运行test_storage_split_repositories/test_storage_spec_gaps/test_sec_company_meta/test_upload_company_meta，并按实际未覆盖风险补test_rebuild_staged_store/test_delete_entry_staged_delete/test_upload_overwrite_batch/test_destructive_inventory_contraction/test_batch_admission_classification；它们只读运行，不在可编辑allowlist。命令以 --noconftest、禁默认 addopts/cache、unique COVERAGE_FILE 隔离；pyright 所有修改/新增代码；每个修改 production 模块综合 coverage >=80%，不能仅函数片段。若新 test 需要外部服务则先报告缺口，不拿跳过当通过。
- 每函数完整中文 Args/Returns/Raises 与真实参数对应、全注解，无新增 Any/object/cast/typeignore/generic decorator。README 在 green 后写当前实现、准确注明advisory、当前POSIX部署、Windows未激活/primitive测试及poison范围。
- implementation artifact 记录实际命令/结果、所有源 hash/bytes、baseline 增量、无配置/生产 I/O、残余风险分类；停给 Root 独立双审和本地 checkpoint。全业务链/原十 shape/真实 provider 验收仍 OPEN。
