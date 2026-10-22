# S4a 下一 bounded CAS / 非物理转移契约候选 v2

状态：PLAN candidate，仅供 Root/A/B 裁决。不是当前 body gate 的追加授权，不修改正在实施的 body 代码，也不表示 S4a 已接受。Root 已接受 G1–G4 作为保守切片解释；本计划仍待 CAS-R1 修复复审和新 freeze，不表示完整 S4a 已接受。

本轮仅按 CONTROL `docs/reviews/fins-native-file-history-S4a-CAS-plan-fix-handoff-20261022-v1.json`（SHA256 `af0157563756e3103545c2a6bbdae3ac1eb3bc77e5c9e9c2874e42fa601ef111`）修复 CAS-R1：新增 PREPARED 显式核原 P1 retention 等式；v1、父计划与活跃 body 代码不变。

## 1. 稳定输入与切片

CONTROL=`/Users/wsk/Documents/ChatGPT/投资agent`；SOURCE=`/Users/wsk/workspace/dayu-agent`。

- inventory：CONTROL `workspace/tmp/s4a-resume-20261022/next-cas-inventory/summary.json`，SHA256 `c0256218b453f807893e341eb74fd2af29f74b06ae99dec7f8e565eef022b1b7`，已完整读取及核 hash。
- accepted v8：SOURCE `docs/reviews/fins-native-file-history-S4a-plan-v8-20261021.md`，SHA256 `5d174d83249f34ac3ad1a233b21a1582b98839082b9a02fc2c322a66a8434404`，复用此前完整阅读并复核 §4。
- body v2：CONTROL `docs/reviews/fins-native-file-history-S4a-body-candidate-contract-20261022-v2.md`，SHA256 `572d3021052016f276cc8d7f25a513087fdc83185e563f4a272aa7f563bbc6c8`，复用此前完整阅读；不是本轮 body 代码验收证明。
- 稳定 subset：CONTROL `workspace/tmp/s4a-resume-20261022/accepted-subset-v1/dayu/fins/storage/native_history_journal.py`，SHA256 `11ea03625d1ff33bc70b9b8cfe9e792e8e873b85a4c1c9a2b03cd7892e260b1d`；读取 codec/read/create/资源相关段。领域为 SOURCE `dayu/fins/domain/file_history.py`，父计划 v3 §2/§6/§8.1 为语义依据。

本候选只规划 `replace_operation(expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1) -> None` 及必要私有校验/测试。不读变化中的 isolated journal/test；不发明 public DTO、generation、receipt、authority token 或 registry。首次冻结、delete 新增、after、预算、record、实际恢复与 cleanup 本轮不实现，逐项明确拒绝条件如下。

## 2. canonical CAS 与恒定字段

在同 store RLock 内，先拒 poisoned 或 create_directories=False；严格校验 expected/updated 为领域类型且 operation_id 相同。固定路径仅 operations/<operation_id>.json，不接受 Path/JSON。通过既有安全 bootstrap 完整读取磁盘 canonical bytes、解析其原 P1、exact policy readback、验证 repository/store/backend；不可用 caller expected.policy 或当前 P2 替代磁盘 P1。

用 P1 分别 encode expected 与 updated，完整 decode/re-encode 自校验、节点/字节/cap/交叉配对均成立。原磁盘 bytes 必须逐字节等于 encode(expected,P1)，否则 CONFLICT 且零替换；缺文件 NOT_FOUND，损坏 INVALID_RECORD，绝不当 create。不能只比较 dataclass、mtime、hash、状态或部分字段。所有比较都用完整冻结 canonical bytes，typed metadata Mapping 的可变底层不得在校验后再次影响写入 bytes。

无 generation 字段。正式 replace 前在同目录 fd 上再次有界读当前文件并核原 dev/ino、名字绑定、完整 expected bytes；漂移 CONFLICT/身份错误且不覆盖。此检查与 os.replace 之间仍无跨进程原子 compare-and-swap；S4b 必须持真实 native 单 writer guard 和既定锁序。本 slice 只提供该前提下的条件替换，不能声称 RLock 防住外部 writer。

恒定字段：operation_id、ticker、repository_id、store_id、policy_id、policy_sha256、created_at、before_target_exists、before_manifest。read_attempts 在本入口始终逐字段不变。本轮 targets_frozen、prepared_manifest、after_manifest、assignments、delete_targets 也全部不变（后续专用门再开放）。旧 target 不可删除/替换；其 target_id、file_version_id、final_key、staging_key、L/H、content_type、metadata、recorded_at、retain_until、location_kind、已知 VersionIds、record_candidate、failure_code 全部不变，唯一可能变化为下表许可的 target_state。旧 delete 每一项及顺序保持原样。

成功一次只执行下列一个动作：新增一个 PREPARED；推进一个 dispatch marker；或只改一个 operation state。禁止组合多个动作、批量 target 推进、添加同时 dispatch、状态停止同时删证据。expected==updated 一律 CONFLICT：本接口不是重发许可或已成功替换的自动 ACK；上次响应未知后磁盘已等于 updated 也不以 stale expected 幂等成功。只读观察使用 read_operation。

## 3. 冻结措辞与 target 状态表

候选裁决 G1：v8 §4“冻后拒公开 mutation”解释为禁止新增/删除/改写业务 target/delete/metadata 集合及 intent 身份；不禁止 owner 对既有冻结 target 写已明确允许的内部状态 marker。否则 v8 同段的冻后 STAGED→COPY_DISPATCHED 无法成立。方法虽名为 replace_operation，仍是未激活 storage owner 内部 primitive，不能给业务调用者直接作为任意 mutation API。该解释须 Root 明确接受，不能让 coder 自选。

下表所有允许项都要求 operation 为 OPEN；既有完整领域合法性先于边检查。其它 target 全部不变，目标集合立即按 final_key UTF-8 排序。

| old target | updated target | 未冻 | 已冻 | 本轮门 |
|---|---|---|---|---|
| 不存在 | PREPARED | 允许 | 拒绝 | 仅新增一个，§4 body 门 |
| PREPARED | PUT_DISPATCHED | 允许 | 领域非法 | 原 body 仍须 exact 验证；先持久 marker |
| PUT_DISPATCHED | STAGED | 拒绝 | 领域非法 | SDK 成功入口留 S4b |
| STAGED | COPY_DISPATCHED | 拒绝 | 允许 | 既有完整 prepared 冻结必须存在；body exact 验证 |
| COPY_DISPATCHED | COPIED | 拒绝 | 拒绝 | SDK 成功入口留 S4b |
| COPIED | READ_VERIFIED | 拒绝 | 拒绝 | S4b 原 GET/token/COMPLETE 原子门 |
| READ_VERIFIED | RECORD_DURABLE | 拒绝 | 拒绝 | 后续 S4a publish_record_and_advance |
| 任意 | 同态但其它字段变化/跳级/倒退/删除 | 拒绝 | 拒绝 | 无例外 |

任一既有 target 含 PUT_DISPATCHED/COPY_DISPATCHED 时，禁止新增 target 和新的 dispatch；唯一候选写边为 §5 的 OPEN→HALTED。不能把 marker 原样重写或从 marker 回退证明 RPC 未发。新 marker 必须原 state 紧邻；成功返回仅证明“marker 耐久”，不证明 RPC 已发/可重复。实际唯一 RPC、当前 P1/P2 caps/retention 时钟门及真正 owner liveness 由 S4b 接线保障，当前没有 RPC。

## 4. 新 PREPARED 与 body / orphan

新 intent 必须是完整合法 NativePublishIntent，PREPARED，版本/candidate/failure_code 均 null；同 operation/P1/ticker，ID/file_version_id/final_key 不与旧集合冲突，publish+delete 总量按 P1 cap。

CAS-R1：仅对本次新增的 PREPARED，显式要求 `retain_until == ceil_UTC_whole_second(recorded_at + P1.retention_seconds)`。P1 必须为本次磁盘 operation 持久引用并已 exact readback 的原 policy。用 UTC datetime 精确算术先加整数 retention 秒；若结果 microsecond 非零，清零 microsecond 并加1秒，若已为整秒则保持，不能无条件加1秒、向下截断或用浮点 timestamp 取整。短于、长于该唯一截止、错误取整，及相加/向上取整导致 datetime 算术或范围溢出，均在创建 temp/replace 之前固定 INVALID_RECORD。不得改写 caller 的 recorded_at/retain_until，不改变旧 journal、body 或私有成功项，也不派发 RPC；不以领域对象合法或 canonical roundtrip 成功替代此等式门。

此等式仅为新 target 准入：旧 target 时间保持不可变，历史 codec/读取不新增重算或拒读。不得改用当前 P2 retention，不引入 now/当前远端 cap/保留时限物理检查；这些仍属 S4b。实现只需本地精确时间算术，不引 SDK 依赖、不修改受保护生产文件、不扩 public API/wire/enum。

要求本 store 的 body v2 成功创建私有项仍存在、精确匹配 operation/target/P1/L/H/dev/ino、未 poisoned；fresh verify、磁盘 orphan、caller 同字节源、计数均不能补该项。再次通过 owner 固定路径核 body L/H/真实 EOF/成功 close，重核 inode 和目录链；持久证据来自 body v2 的 operations 父目录及 body 子目录两层成功门，不以只读 verify 的返回值替代。此私有项只是本实例成功创建事实，不是完整 intent 或 live owner 的证明，不扩展为 public capability。

实际新增 PREPARED 必须由同一仍活动真实 owner 持原 intent 调用。S4a 不能自证该事实；下一实施说明和测试必须明确 synthetic fixture 只证明本地 gate，S4b 才证明原 intent 调用链。fresh store 无成功项即拒新增，即使已完整 V；不能在这里由 body 重造业务位置。CAS 成功后不允许该项用于另一个 intent；该 target 已登记且 ID/内容不可更换。CAS 失败不得据此自动重试/重建，先按失败类型阻断；durability unknown 后实例 poisoned。

已有 PREPARED→PUT_DISPATCHED 与冻后 STAGED→COPY_DISPATCHED 可在正确恢复/owner 前提下使用原已登记 intent，不要求 fresh store 重造成功项；须按 body v2 V 核原 body。这不授权 fresh recovery 绕过未冻 ABORTED 分类或自行派发，真实恢复准入留 S4b。COPIED+ 无本轮 marker边，不强制 body 存在。

## 5. operation 边与尚无物理证据的门

| old operation | updated operation | 本轮候选裁决 |
|---|---|---|
| OPEN | OPEN | 仅 §3 三种 target 动作；其它变化拒绝 |
| OPEN | HALTED | 允许单独停止，所有其它字段原样保留；含未知 dispatch 亦可 |
| OPEN 未冻 | ABORTED | 候选允许：所有 targets 仅 PREPARED/STAGED、无未知 dispatch、after=null；其它字段全不变 |
| OPEN 已冻 | ABORTED | 拒绝 |
| OPEN | METADATA_COMMITTED/CLEANUP_PENDING/DONE | 拒绝 |
| METADATA_COMMITTED | CLEANUP_PENDING/DONE | 本轮拒绝，须真实本 operation cleanup 实证门 |
| CLEANUP_PENDING | DONE | 本轮拒绝，须 cleanup 实证门 |
| HALTED/ABORTED/DONE | 任意（含自身） | 拒绝；不复活、不重写 |
| 其它未列组合 | 任意 | 拒绝，不留 UNKNOWN 给实现者 |

G2 候选解释：OPEN→HALTED 是只收紧权限的停止记录，无需捏造 failure_code 或修改未知 marker；该记录写失败也先阻断当前 writer，不声称 HALTED 已持久。OPEN→ABORTED 只记录 v8 明示的无未知 dispatch、未冻已知阶段取消，不执行/证明 FS 回滚、lease 退出或允许新 batch。若存在仍在途 read reservation 或其它 evidence ambiguity，真实 owner/recovery 不得申请 ABORTED；本轮保守静态门额外拒存在 RESERVED 的 ABORTED，交 Root 审核此收紧。不得靠 ABORTED 后自行清残留或自动发新 operation。

G3 候选切片裁决：首次 targets_frozen+prepared_manifest 必须完整重扫原 staging 元数据树，不能只接受 caller manifest；本 slice 不实现该 scanner/closure oracle，因此无论 targets 是否已 STAGED，包括 metadata-only 空 targets，都拒首次冻结。同理 delete 新增依赖 before 的精确位置/旧 ref 证据，after/assignments 依赖 record/metadata oracle，本轮全部拒绝。后续 S4a 单独冻结相关 oracle 后再扩入口，不能用“non-physical”概括性放行。COPY marker 测试只使用已严格解码的合法冻结 fixture，不宣称本轮已能产生真实全链条冻结。

G4 候选切片裁决：cleanup/DONE 是物理清理结果，不由 caller state 标量证明。v8 的这些最终边仍有效，但本轮没有 cleanup owner/证据门故关闭；既有合法 committed/cleanup/DONE 仍可读取，绝不为此检查当前 ticker 树或强制 body 存在。不新增仅凭 absence 或目录项数量放行的临时实现。METADATA_COMMITTED→HALTED 等未明示边本轮也拒绝，不擅自补全父状态机。

## 6. 固定写入、耐久与异常

所有结构/CAS/状态/body门成功后，固定 operations 同目录安全 O_EXCL 0600 temp，按冻结 updated bytes 完整短写循环→flush（如使用 buffer）→file fsync→成功 close→验证 temp 名称/fd 原 inode及 exact bytes。随后再次验证当前 final==expected 与目录链，原子 replace temp→<id>.json，再核 final 与本次 temp 原 inode、exact updated bytes，operations parent dir fsync/成功 close；全部资源成功关闭才返回。

不覆盖其它 operation，不 unlink 旧 body/metadata/未知 temp；replace 会移走本调用 temp 名称，不按 create-once hardlink nlink=2 逻辑猜自己已发布。旧 journal 若含 accepted owner 合法双名残留，读取规则仍可识别，但本轮写前保守拒绝该未清理 alias（CONFLICT），保留现场；不能删除旧 temp 以凑单链接。保留已出生的不确定 temp/final，禁止异常 finally 无条件清理。

纯非法参数/非法边/expected冲突且所有资源已成功关闭：固定 INVALID_RECORD/CAPACITY/CONFLICT/NOT_FOUND，零 replace；不必 poison。开始候选文件写入后任何 I/O、验证、取消或 close 失败均不可逆 poison；磁盘读取/body核验暴露损坏/身份或资源不确定亦 poison。replace 前确知失败只能报告未完成；replace 已执行但 dir fsync/close/readback 失败为 durability unknown，不能断言旧或新已 durable，不能再写 HALTED 假装成功。后续写入口均拒；read-only fresh 只能按实际磁盘分类，不在本 slice 实现恢复。

异常严格复用 `_merge_cleanup_error`：primary control 永远保留原对象；ordinary primary+cleanup control 选首个 cleanup control 原对象；otherwise 保留 ordinary primary；无 primary 选 cleanup；继续关闭所有已出生资源。四种控制流不封装为普通错误；保留既有安全错误 ABI，不扩 enum/动态错误消息。任何中途失败不返回 None 成功，且不授权后续 dispatch。

## 7. 下一实施必测（本文不运行）

1. 完整 canonical expected stale、不同 policy、不同 id、损坏/缺文件、非 canonical 字节、同态 no-op、updated 已在磁盘但 expected 旧值：拒绝且零 replace；旧 P1 在 P2 轮换后按原策略读/编码。
2. 每个恒定字段与旧 target/delete 字段单独篡改拒绝；read_attempts 的 append/COMPLETE/FAILED 即使结构合法也拒绝。两个 target 同时变化、加 target+marker、HALTED+改证据拒绝；z→a 新增后排序正确。
3. §3 全边/跳级/倒退/跨冻结组合；合成 STAGED/COPIED/READ_VERIFIED/RECORD_DURABLE 的结构正确输入也不能绕过物理门。其它 target 有 dispatch 时阻断新 marker/新增，HALTED 唯一可写；fresh marker 不重发。
4. 新 PREPARED 需同实例成功 body 项；fresh V/orphan/同 L/H/换 inode/错 P1/缺 body均拒。source已成功关闭及两层目录耐久来自 body gate；静态私有项不被测试宣称真实 owner。PREPARED/STAGED marker前 body不符拒，COPIED+不额外要求body。
5. CAS-R1：新 PREPARED 的 P1 整秒与带 microsecond 向上整秒正例；过短/过长/向下取整/整秒错误再加1秒反例；P1 retention != P2 时只匹配原 P1 的通过、仅匹配 P2 的拒绝；相加溢出及 ceil 加1秒溢出均固定 INVALID_RECORD。每个拒绝断言零 temp/replace/dispatch，caller 时间、旧 journal/body/memo 原样；已有 target/历史 codec 不受新等式门重算或扩大拒读。
6. §5 全 operation 边，包括空 targets ABORTED、已冻 ABORTED、RESERVED ABORTED、HALTED 停止和停止失败；ABORTED 不执行 FS cleanup/新 batch。首次 freeze（含空 manifest）、delete新增、after/assignments、cleanup/DONE 全部拒绝。
7. temp create/write/flush/fsync/close、replace 前二次 CAS、replace、readback、dir fsync/close 故障；前后磁盘旧/新可观察与成功报告严格区分。symlink/hardlink/权限/UID/路径替换、短写、名字inode绑定、合法旧双名残留拒写保留。
8. 四种控制流逐项覆盖主控+普通/控制cleanup、普通主错+source/body/file/dir cleanup控制、无主错后普通再控制、多个控制；对象identity与继续关闭、poison和零成功/零dispatch。
9. 同实例并发序列化、第二个 stale expected 冲突；跨 store/进程竞争仅演示不具有真实线性化保证，不能把测试PASS替代S4b guard。准确回归/覆盖率/静态范围由body验收后的新freeze决定，不借当前64项证明新代码。

## 8. 精确剩余 gap 与交付

G1 冻结措辞解释、G2 ABORTED 静态收紧/停止语义、G3 oracle尚缺而关闭首次冻结/delete/after、G4 cleanup事实门缺失，已由本次修复 handoff 记录 Root 接受为保守切片解释；CAS-R1 修复仍待 A/B 复审，不假称完整父阶段通过。采用它们不改 v8 最终责任，但使下一 slice 有明确拒绝面；若 Root 要本 slice 完成首次冻结或 cleanup，必须先扩计划/冻结 oracle 实现范围，不能交 coder 临场补。

真实 active owner/原 intent、恢复分类、跨进程 guard 是已知后续接线缺口；本候选不给它们伪证明。body代码仍在当前gate，下一实施必须等其验收、重新读取最终固定源，再经A/B/Root review及新handoff。本轮唯一create-once本文件，无源码/测试/README/config/index写入，无产品测试、SDK/网络、commit或子agent。
