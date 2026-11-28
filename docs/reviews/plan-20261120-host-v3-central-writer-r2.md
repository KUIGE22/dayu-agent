# HostStore V3 中央 writer 与原生时钟计划 R2

R2 替换 R1 的基线、A2.2b0 实施约束和 native 前置，保留原唯一中央事务、ADMIN 先行、鉴权、READBACK_AS_REQUIRED 与 NO_IO 依赖。原 SHA-256 17e9d62480bf524da95ebf7e15ea830bb7b2956face0ff67c734a4ecae425605。当前只交付计划，生产写 owner 另行验收。 [R1](plan-20261120-host-v3-central-writer.md) [时钟真源 §6.2 L498](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:498>)

## 确切集成事实

主隔离树 /Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119，clean HEAD e65651bac15cdc79a164fb151a49965404b1f6dd，tree 885c1cbff59f0e707ce360c172f6b5c2f8658a22，纯 A2.2a 已接受 f9ec1e2b5bf75ca84ea99b92150e685b9cee98bb 为 ancestor。原设计 SHA-256 89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81。实施前复验下列 exact 盘源。

| 文件或证据 | SHA-256 |
| --- | --- |
| dayu/process_liveness.py | 8687d1971a4c7585416208a5d0e614865aa1f404d0ddabdab6a031f384f8810f |
| dayu/packaging/host_store_v3/runtime_broker_handlers.py | 103b7c8e9ab36c413f4922627e6909d1b15ff1ad74a430a886a6f0f647bf1606 |
| dayu/host/host_store_v3_operation_contracts.py | 025eebe0a872a335e2ba7f8e4e1568dac74b3bb23ae4b2606506f993c6174f15 |
| dayu/host/host_store_schema.py | 78de2d9505231c1e49e0329c1c51172c9342d2b8c510538369692f221fd45be2 |
| dayu/packaging/host_store_v3/receipt_archive.py | 7e1de30d22e0265abf1b164868ba37a8ae8a98eb2163ed3e99a91f89a88c8e59 |
| dayu/host/host_store_schema_fence.py | 6f172f3127735d0df202c04c7cc8b3231d2aa461b92cb59f2209f870602b6e74 |
| dayu/packaging/host_store_v3/runtime_broker.py | c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880 |
| 官方组合验收 | e4bd0425277e0a6d729a2ce0f11ab6fdb64d305d3d1f9569a0e214ed8b4d6fcd |
| Linux clock probe / 结果 | 1803de067025193dbd98bfe705c8d948bd63c818c0bc1c7620086cf08dd1dba8 / 49ee8196165679d82ec55eeb33a2387c29e8ede49b6f15762a411ce9048829e2 |

继任目录 b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626 已合入。组合 C07 后继验收用纯 R3、实际 A0/SQLite 得 33,688,063 B 完整逻辑结果、33,689,734 B wrapper、33,691,382 B 混合档。原快照三切点回滚，合成 commit 后子进程未发 ACK，fresh cold read 和原 live/archive 比对通过。548 项通过、4 项跳过，真实 P0 wheel 仍为 NOT_ACTIVATED。组合中的 writer seed 保持原样，没有正式 M、ADMIN、授权 caller 或实际 FINALIZE。后续 owner 使用已存在的 project_verified_open_capacity 和同快照完整 OPEN 见证，原 aggregate API 只供诊断。 [集成验收](integrated-e65651b/validation.json)

## A2.2b0 独立可实现单元

实现 Linux 时钟事实和 pure continuity guard。当前正数 epoch 要求非零 boot/M/定义回执；P0 stub、9/44 静态 read bodies、真实激活/完整 registry 未齐。只有合格的 private ADMIN ordinal1 可以成为第一条提交。本单元不打开 SQLite、mint authority、变更 registry/运行入口、计算 M 或写 writer。第一期平台仅已具备实证的 Linux ARM64 non-root；其他平台固定拒绝，无 boot 秒或模拟源 fallback。

### 原生资格和接口

Linux aarch64 6.8.0-117-generic 的数据无关 probe 从 /proc/sys/kernel/random/boot_id 读到合法非零 UUID16，从 /proc/self/timens_offsets 读到两项零偏移，从 /proc/thread-self/ns/time 读到相同 dev/ino。真实 CLOCK_REALTIME/MONOTONIC ns 可转换，parent→fork child→parent 的 OS boot UUID 和 time namespace 一致，monotonic 非递减。结果无 boot UUID、pid 或具体时间。该 probe 未实际切换 namespace 或 reboot，不能视为生产 held-path 或 cross-boot 验收。 [Linux 结果](writer-clock-linux.TAJp59/result.json) [探针](writer-clock-linux.TAJp59/probe.py)

zero offsets 是首期 profile 限制。V3 writer 只存 boot ID 和最后单调 µs，未存 namespace ID/offset。不同 Linux time namespace 可给相同 OS boot 的 clock 注入不同偏移，同 boot UUID 加数值递增不能证明跨进程在同一坐标。对当前实际 namespace 验两个偏移均零，逐次取样前后核同一活动 namespace，使同 OS boot 的跨 broker 比较能使用相同基准。新的真实进程若处于另一已证明 zero-offset namespace，仍使用该基准；namespace inode 不是 OS boot ID。未核/nonzero 必须拒绝，不因为跨进程 monotonic 数碰巧非减放宽。此限定与 L498 不矛盾，未来另审等价 source。

- 在 dayu/process_liveness.py 新增 private `_sample_linux_host_store_clock_v1() -> tuple[bytes, int, int]`，返回实际 OS boot UUID16、native UTC ns、native monotonic ns。入口要求 sys.platform=="linux"、os.uname().machine=="aarch64"、non-root，当前 native tid == os.getpid()。本阶段选择 sole broker 的 leader 单线程采样，实际 /proc/<pid>/timens_offsets 与已见证线程的 namespace 附着在同一 task。函数自有 _LinuxCheckpoint，以绑定原 PID/TID 与本次 scope，避免使用 quiescence 注入时钟、调用者路径或 DFS 读取目标 metadata。复用 _linux_proc_root、_linux_holding、_linux_observer_witness、_linux_open_proc_slot/component 和 _linux_require_fs_type 的原 no-follow、CLOEXEC、procfs/NSFS、关闭语义，不触及旧 F0 BOOT/START preimage。 [现有 procfs primitives](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:1641>)
- 从 verified held /proc 开固定 sys/kernel/random/boot_id，严格按现有 _linux_parse_boot_id 核 lowercase canonical UUID 36B + LF，bounded 37B，UUID(...).bytes 禁零。held 绝对 root 的 PID 分量固定使用实际 os.getpid()；按该 PID 目录开 timens_offsets（对应实测 /proc/self/timens_offsets）。从同 task 开原 `_linux_metadata_time_namespace`，核 magic、NSFS、dev/ino，拒以 time_for_children 或路径文本为实际 namespace。偏移文件 cap256、单 LF 尾部，恰两条 records，monotonic 和 boottime 各一次。每条以该 label 开头、至少一 ASCII SPACE/TAB、字面0、至少一 SPACE/TAB、字面0，可接受内核列对齐，拒其他字段、负0、+0、值非零、空白行、额外换行或越界。先核 boot/offsets/namespace，再各调用一次 `time.clock_gettime_ns(time.CLOCK_REALTIME)` 与 `time.clock_gettime_ns(time.CLOCK_MONOTONIC)`。之后用 fresh 原路径及 held scope 再核 procfs/root dev/ino、实际 PID/TID、原 boot bytes、零偏移和当前 namespace dev/ino 与 before 相同。路径替换、FD 身份漂移、截断、errno、关闭失败弃样。产品不注入路径、原生值、process FD 或任意 callback。 [原 boot parser/NSFS](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/process_liveness.py:2647>)
- 在现有 runtime_broker_handlers.py 定义 exact frozen slots `HostStoreClockSampleV1(boot_id: bytes, utc_us: int, monotonic_us: int)` 和私有用途的 `HostStoreClockV1.sample(self) -> HostStoreClockSampleV1`，不接外部 authority 或 raw source。精确非负 int ns 各一次 //1000，拒 bool/subclass 和超界。L498 样本 UTC 域为 0..253402300799999999；committing UTC 大于0，保证 A0 key101 和非 seed writer。monotonic_us 为 0..2^63−1。返回值只是事实。固定 `HOST_STORE_WRITER_CLOCK_UNPROVEN`、`HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID`，去原异常链/raw values；正式 owner 向 wire 映射既有 INTERNAL_INTEGRITY。
- 同模块 `_check_host_store_writer_clock_v1(previous: WriterRecordV1, sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes]) -> None` 为 pure guard，无 syscall/权限。检 exact DTO、bstr16 非零、范围和 committing UTC。epoch0 requires 原 exact writer seed 且 chain set 空；非 seed 的 set 元素皆 exact nonzero UUID16，且含 previous.boot_id。同 boot UTC 和 mono 都 ≥，跨 boot 仅核 UTC ≥、新 UUID 未见过，再由真实 owner 记录新 monotonic 锚。等值合法。现在 set 仅作纯已给事实，后续真正 owner 必须从同份健康 live + SEALED chain 导出，不能接受 caller set/只读 head/缓存；返回 None 不授权。时钟只在首次 fresh 后取一次，same-key/readback/terminal 不再采业务时钟。

### 写集与验收

仅允许 dayu/process_liveness.py、dayu/packaging/host_store_v3/runtime_broker_handlers.py、新 tests/application/test_host_store_v3_writer_clock.py、dayu/host/README.md、tests/README.md。旧 PID/boot fallback、F0 BOOT/START 域、schema、P0 CLI、registry、wheel 文件清单与旧纯 R3/归档合同不改。复用既有底层助手，不加泛化 platform SPI。按仓库规范补中文 Args/Returns/Raises。

1. Linux ARM64 non-root 合成审核 guest 中跑真实新 source。parent→fresh exec child→parent 验原 boot 字节、同核时间基准、真实对齐格式、时钟范围、mono 非递减、reader owner pid/tid、无 writable FD、CLOEXEC 且重复采样无泄漏。原探针只 fork，本验收明确新进程；真实 clock UTC 保证范围，时间回退由 pure guard 测。真实 reboot 若可得，另核 UUID 实际变化；本报告禁止将重启进程、实验假 boot 或故障注入称为 reboot 资格。
2. 分开验证同 boot UTC/monotonic 回退、等值、跨 boot 不比 monotonic、UTC 回退、历史 A→B→A、缺 previous boot/非法 seed/集合项目，0 UTC 可采不可提交。native 拒夹具覆盖损坏/短/长/零 UUID、重复或未知 offset、空行/非零、出乎预期的 errno、错误 thread/平台、procfs/path/namespace replacement、bool/overflow，保证关闭资源与固定错误。必须记录实际进入 source 还是 mock 恶劣分支。真实 namespace shift 需要独立权限或同一合成 owner 可达，权限拒绝时只算 observed/fault injection，不能签成真实切换通过。
3. 梯次检查影响的 F0 Linux 进程证据、9项 V3 读及 R3/容量/FD、P0 exact 五段 wheel、Ruff/Pyright 和改动源码分支≥80%。保持官方 P0 `NOT_ACTIVATED`，独审 H/M/L 0/0/0 后仅验收 clock 依赖。

## 中央接入仍按 R1

clock 通过以后，实际已验证安装、完整静态 44、fixture registry、真实 private ADMIN 三段和 M/定义回执仍是普通 writer 的前驱。CANCEL 真事务后续负责在同一核准 scope 做 run CAS、106 列物理 A0 INSERT、完整 singleton CAS、唯一 COMMIT，并经 fresh 独立连接核原 live/SEALED receipt 与原持久 result，证据不足保留 READBACK_AS_REQUIRED。真实 PREPARE、boot-book、普通大结果 wire 所有权与 last_transaction_sha256 byte provenance 仍需核准。当前合成 A0 大包证据和 pure clock 不提供任何这些能力。随后 NO_IO 通过同一 owner 接真实 PG-issued 模拟数据、保护 PREPARATION 原父和 actual receipt；PG consume/publish 另按原协议。 [事务与冷读回细则](plan-20261120-host-v3-central-writer.md:33)
