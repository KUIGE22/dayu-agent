# Fins Native File History S4a — journal 持久状态机实施计划 v1

**状态：待独立 plan review；尚未接受 S4a 代码或启用 native 文件历史。** 本计划的实施输入是 `docs/reviews/fins-native-file-history-S4a-plan-input-freeze-v1-20261021.json`（SHA-256 `10225ac7f40609abd6c6b7a99b90c47b721cbf367ad048ab367532d0c5d8d51c`），HEAD `7369acdbdc6f36d74a13c35c2756658823f864e4`，index 空。S3b 父级已在 `5b82e92cc8cb36fee679fd32b6df26791fee6221` 接受；完整设计真源是 `docs/reviews/fins-native-file-history-plan-v3.md`（SHA-256 `6d97bb821798f9c66c189dce68993d083d517b849c0b3bebbdcaf0c001f347ff`）§2、§3、§6、§6.1、§8、§9.1、§10。若这些输入或 required absences 漂移，先重新冻结，再审查或实施。

## 1. 目标、边界和交付

只新增 `dayu/fins/storage/native_history_journal.py` 和 `tests/fins/test_native_file_history_batch.py`。S4a 交付可 fresh reload 的 exact operation codec、固定目录 journal create-once/条件替换、有界 body candidate owner、读额度的持久 append/恢复核算、target/operation 状态转移、三个完整 metadata manifest 与 assignment 校验。模块复用已接受的 `NativeHistoryOperationV1` 等领域类型和 `NativeHistoryRecordStore`，不造第二套 wire 模型。普通 `remote_ops` 与现有 FS 方向 journal 保持各自所有权。

本切片没有 SDK RPC、Host/startup、真实 batch publish、FS swap、历史 reader、SEC/CN/HK/rejected/rescue 接线，也不修改 `WriterLease`、既有生产文件、README 或其它测试。**当前 `WriterLease` 只有 `release()`，没有 `native_operation()`；它是受保护的 dirty 文件。** S4a 的 journal API 是未激活的 storage primitive；S4b 必须在原定 schema SH → recovery → ticker → 新增的真实 native writer guard 锁序内调用它，且先补上该 guard 并单独冻结/审查。S4a 的进程内序列化和比较当前磁盘字节不能单独宣称跨进程线性化，也不能作为发布许可。

## 2. 固定 owner 与 API

`NativeHistoryJournalStore(workspace_root: Path, policy: NativeHistoryPolicy, *, create_directories: bool)` 绑定同一个 workspace/repository/store/policy，固定根 `.dayu/fins_history/v1/<repository_uuid>/operations/`；只接受规范 operation id、target UUID 和相对 metadata 路径，绝不接受任意 journal/body/metadata 绝对路径、URL、credentials 或 caller JSON dict。`create_directories=False` 不建立目录、不写入。目录逐级验证、0700；regular file 同 UID、0600、拒 symlink/hardlink alias 与路径替换；读用 nofollow/open-fd/stat，bounded EOF 和成功 close。operation 路径是 `<operation_id>.json`，body 路径是 `<operation_id>/<target_uuid>.body`，metadata candidate 是 `<operation_id>/metadata/<relative_path>`。

建议的最小 typed seam：`create_operation_once(initial: NativeHistoryOperationV1) -> None`、`read_operation(operation_id: str) -> NativeHistoryOperationV1`、`replace_operation(expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1) -> None`、`freeze_candidate(operation_id: str, target_id: UUID, owned_source: BinaryIO, expected_length: int, expected_sha256: str) -> None`、`verify_candidate(operation_id: str, target_id: UUID, expected_length: int, expected_sha256: str) -> None`。`replace_operation` 先完整读取磁盘当前 canonical bytes，与 `encode(expected)` **逐字节相等**才转换并替换；不同则 `CONFLICT`，不覆盖。无新增 wire revision/generation。调用方必须持同 operation 的真实外层单 writer 所有权；同一 store 内 RLock 仅防本实例重入。S4b 的 body Path 必须由 journal owner 的私有固定根方法导出，仅供同包 S3 方法，S3 再 nofollow 打开、重核 dev/ino/UID/L/H；不给业务调用者 Path，也不允许自己拼调用方路径。

`create_operation_once` 仅接受初始 `OPEN`、未冻、空 targets/deletes/attempts、null prepared/after、空 assignments；在实际 begin 的 SH+ticker owner 内先扫描 `workspace_root/portfolio/<ticker>`，核 `before_target_exists` 和整个 before manifest，再 create-once。真实 S4b 必须在同锁内完成复制与 begin；如果复制/扫描间有不可解释差异，停止，不能重捕获。相同完整 canonical bytes 才幂等；同 id 不同内容冲突。body candidate 先于 PREPARED intent 耐久化，异常留下的孤立 candidate 只可被同 id/target/L/H 的后续精确核验消费，不得自动删或当已发布。

## 3. Operation codec 与容量

顶层 exact keys 为 `schema,version,operation_id,ticker,repository_id,store_id,policy_id,policy_sha256,created_at,state,targets_frozen,targets,delete_targets,read_attempts,before_target_exists,before_manifest,prepared_manifest,after_manifest,assignments`。`schema="dayu.fins.native-history-operation"`，`version` 为 exact int 1；所有键必需。`NativePublishIntent` 的 exact 字段除设计文档 §6 所列外，还必须包含当前 S1 实际类型的 **`location_kind`**；其余为 target/file UUID、final/staging key、H/L、content_type、metadata、recorded_at/retain_until、target_state、两个 nullable VersionId、nullable record_candidate、nullable failure_code。子对象使用 S1 的 exact record/ref 规则；UUID、timestamp、枚举、bool、int、null 必须严格区分。`delete_targets`、`read_attempts`、三个 manifest、assignments 逐字段闭合，不接受未知、缺少、重复键或混用旧 schema。

使用 UTF-8、`ensure_ascii=False`、sort keys、紧凑分隔符、禁止 NaN/Infinity、无尾换行；先按 policy 上限读取 `cap+1` 并确认 EOF/close，再限制深度≤10、节点数≤`4096+targets*8192+attempts*32+metadata_files*128`，拒 duplicate/trailing/非法 UTF-8/非 canonical re-encode。文件 cap 精确为 `65536+max_operation_targets*262144+max_backend_attempts*1024+max_metadata_files*32768` bytes；I64 每步乘加溢出先拒，不能裁剪。publish+delete 合计≤target cap；attempt 数≤backend cap；每份 manifest 的文件数和总 bytes 分别≤policy cap；每 intent metadata≤256 pairs 且 UTF-8 键值合计≤2048。写前先完整 encode→decode 自校验，保证下一次以同 policy 可读取；policy/repository/store 身份与绑定原值完全一致。

## 4. 转移、持久预留与恢复

`replace_operation` 对同一 id 的身份、created_at、before 快照、已冻结 target/delete 集合和历史 attempt 前缀保持不可变；仅允许未冻 OPEN 追加新 PREPARED intent/delete，body 必须已核耐久。commit 首次冻结同次替换写完整排序 targets、deletes、`prepared_manifest` 与 `targets_frozen=true`；冻后拒公开 mutation。完整冻结前禁止 `COPY_DISPATCHED`；冻结时所有 publish target 至少 STAGED。metadata-only 可冻空 targets/assignments 和空 prepared manifest，null 不等于空。

每 target 只可前进：`PREPARED → PUT_DISPATCHED → STAGED → COPY_DISPATCHED → COPIED → READ_VERIFIED → RECORD_DURABLE`，既有 S1 nullable/version/candidate 约束必须同时成立；不能跳级、倒退、替换已知 VersionId/H/L/id/time。PUT/COPY marker 先于唯一 RPC durable；重启看见任一 `*_DISPATCHED`，不论实际 RPC 是否已发，分流 `HALTED`/`OUTCOME_UNKNOWN`，不得自动重发、HEAD latest、list、delete 或换 operation id。未知 outcome 的 HALTED 持久写本身也可能失败，故恢复先拒 writer 再尝试保守记录，不把记录成功当判定前提。未冻且只有已知 PREPARED/STAGED 可 ABORTED；已冻只能凭原 evidence 继续。`OPEN → METADATA_COMMITTED` 需要 S4b 实际 FS 方向 journal、完整 manifest 和 swap 证据；S4a 的纯转移校验不能单独批准这一步，S4b 必须补 owner 侧证据门。`METADATA_COMMITTED → CLEANUP_PENDING|DONE`、`CLEANUP_PENDING → DONE` 只可清本 operation 的允许残留；ABORTED/DONE/HALTED 不复活。

GET 前新 `NativeReadAttempt` 必须在 journal durable append：ordinal 从 1 连续、`reserved_bytes=L+1`、outcome RESERVED、actual=null；target_id/ref 二选一。旧历史 ref 要在冻结 before 元数据对应位置有证据，不能仅凭一个 UUID。恢复累计所有历史 reserved bytes 和 attempts，含 RESERVED，永不退款/重用；预算与原 policy 和当前更紧 host cap 同时核验。结果仅在完整 body EOF/close 后可把同一 attempt 改 COMPLETE/FAILED 并记录实际 bytes；崩溃残留 RESERVED 的 actual 保持 null。新 GET 需新 reservation，S4b SDK 必须消费原同一个 token，不能二次 reserve；旧在途 owner 未证实退出则不重读。

恢复分类只读完整 canonical journal 与固定 owner 证据，不以缓存/mtime/目录存在替代。OPEN 未冻按 known/unknown dispatch 裁决；OPEN 已冻且 after=null 先核 prepared 树和 body/record 需要，再从已知版本阶段继续；after 已冻时只允许 staging 每个文件为 prepared 或 after 的精确 bytes，并以已核 candidate 补完。METADATA_COMMITTED/CLEANUP_PENDING/DONE 不重新比对后续 ticker current 树、不重新 RPC、不覆盖 B batch；内部 ref/record/policy 必须完整复核。ABORTED 不重发，HALTED 继续阻止 workspace writer，普通模式也不能通过关闭 feature 接管。

## 5. Body、manifest 与 assignment

`freeze_candidate` 接管已打开 `owned_source` 的关闭责任，按 policy `max_object_bytes` 分块读到真实 EOF，核 exact L/H，完整写固定同目录 0600 temp→file fsync→成功 close→no-replace create-once→parent dir fsync/close；成功后才可 journal PREPARED。存在最终 body 时完整有界逐字节比对才幂等，冲突不覆盖。任何 failure/cancellation/close 不明保留证据并拒后续 dispatch；不能把 body bytes 放 journal。只在未提交且后续确实需要原 bytes 的状态检查 body；已提交态允许合法清理后的缺席。

三个 manifest 都扫描整个固定 ticker metadata 树的 regular files，不忽略未知文件；按 UTF-8 相对路径排序，逐文件 nofollow、UID/regular、完整 L/H/EOF/close，拒 symlink、alias、路径穿越、超过文件数/总字节；不重新序列化用户 metadata。S4a 的 scanner 只接受 owner 派生的 `portfolio/<ticker>`、`.dayu/repo_batches/<operation_id>/<ticker>` 或本 operation 的 candidate 根；不能让调用方递交任意 Path。S4b 承担 native 模式的 metadata-only staging 复制，若树中混有 body 必须在任何 PUT 前拒绝，而非 S4a 默默跳过。before 在 begin 冻结，prepared 在首次 final COPY 前和 targets 同写；after 候选必须由 prepared 原 bytes 加精确新 refs 生成，S4a 的 owner 负责逐文件持久保存于固定 `metadata/`、完整重扫等于预期 after 后，才允许一次替换同时写 after 与 assignments。实际 ref patch、staging 文件替换与 FS swap 留 S4b。

assignment oracle 使用 S3b 三类严格 metadata codec：source/rejected `files[].native_history` 与 processed `files`+`file_history`，逐确切文件位置比对 before/prepared/after 原字节解析结果；本批每 target 恰一个 assignment，位置不重复，ref 等于对应 durable record candidate；保留旧 ref 在同位置不变且可 exact lookup，旧 null 可保留但不能宣称 native 可读；删除项须 before 存在且 after 缺席，替换必须本批 target，新 ref 不得凭空出现。只比较本批 record 与本批 assignment 投影，不把 ticker 全部旧 refs 当本批产物。A 保留+新增 B、metadata-only、删除、替换、rejected/processed 布局都做反例。S4a 能验证候选与持久规则，不因 pure oracle PASS 宣称真实 commit 已发生。

## 6. 写入不确定性与故障注入

可变 journal：同目录 temp 完整写/flush/file fsync/成功 close → 原子 replace → parent dir fsync/成功 close。replace 前确知失败，旧目标仍是候选事实；replace 已执行而 dir fsync/close 失败，结果为 **durability unknown**。所有异常路径不返回“已 durable”；同进程 store 进入不可清除的 poisoned 状态，拒再写、candidate 复用及后续 dispatch，保留 temp/目标/body/staging。即使尝试把 HALTED 写盘失败，也只能报告未知和阻断，不能声称持久 HALTED。新进程必须在旧 owner 真正退出/lease 释放、fresh 读取当前 journal 并交叉核原候选/record/manifest 后按**看到的**旧或新状态分流；破损/冲突/缺证据则 HALTED 或启动失败。尤其旧态/新态出现 dispatch marker 都按 unknown，不能因为 marker 可能在 RPC 前写入而重试。无额外可伪造的 `durable=true` 位。

测试在 temp create/write/flush/file fsync/close、no-replace/replace 前后、dir open/fsync/close、candidate source read/EOF/close、文件候选/metadata candidate 持久化、journal response 记录和 reservation 结果回写各窗口故障注入；明确断言调用者无法继续 dispatch，旧/新磁盘状态 reload 后按证据分流。模拟“dispatch marker 已持久但 RPC 未发”和“RPC 成功但版本未持久”同为 HALTED；还测取消/关闭异常优先级、stale expected CAS、同 id 不同 bytes、symlink/hardlink/权限、超 cap 与最大合法 full journal fresh reload。

## 7. 验收门与后续责任

唯一新测试模块须覆盖 exact codec 的每个 nullable/非法组合、全部状态边、预算与断电窗口、三个完整 manifest/assignment 反例和候选 owner。运行该模块 fresh CPU 测试，S4a 新生产模块完整 statement+branch 合计≥80%，精确新增 Python 路径 Pyright/Black/Ruff 0；保存原始测试与覆盖率证据。独立 A/B code review 与 Root 复核均明确 open H/M/L `0/0/0`，再写本地 checkpoint、只 stage 两个新代码/测试路径及经审查的 S4a 证据，commit 前比对冻结源 pins、required absences、protected dirty50、index 和 diff。README 如需记录实现，另由 Root 对其原工作字节重新冻结并作单独文档增量，不能顺带 stage 既有 WIP。不得 push、PR、激活 feature。

S4b 仍需补真实 `WriterLease.native_operation()`、跨进程 guard 与锁序，所有 `replace_operation` 外层所有权，实际 SDK/record→metadata→FS swap 的证据门、candidate Path 复核、fresh exact VersionId reader 与后续 current tree 不覆盖；S4c 需 SEC/CN/HK/rejected/rescue/startup；S5 需隔离 MinIO/aggregate。十种 shape 原始来源缺席，其完整递归闭包只保留为待审草案，不能由本 S4a 推出来源等价。研究评估→交易提案→模拟成交/账本→收益风险成本业务闭环仍未验收。
