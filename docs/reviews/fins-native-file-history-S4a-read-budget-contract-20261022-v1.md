# S4a 读预算持久化窄契约候选 v1

状态：DEPENDENCY-BLOCKED PLAN CANDIDATE，供后续独立 A/B/Root 审查。当前 body 尚在修复；CAS 只有计划已审，尚未实施。本文件不授权源码生成，不表示 S4a 或业务闭环验收。本文把可生成代码的算法、签名、拒绝面和故障门写实；旧 ref 位置 oracle 尚缺，必须先独立完成该依赖，不能用 stub、caller 证据或新 DTO 使本轮看似可实施。

## 1. 固定输入、核对与所有权

CONTROL=/Users/wsk/Documents/ChatGPT/投资agent；SOURCE=/Users/wsk/workspace/dayu-agent。已按 CONTROL/docs/reviews/fins-native-file-history-S4a-body-code-review-freeze-20261022-v1.json 核对原 SOURCE 全部17项 pins，均 byte/SHA 一致。未读变化中的隔离 journal/test 或当前 A/B code findings。只读取稳定 accepted-subset-v1 的 journal；不是当前 body 最终磁盘快照。

直接依据：inventory summary.json（5262 bytes，44ecf7f1f0a6ffbd43460236536ebcf190a1835aa1e388cbf3e68bf9c11c8b06）；CAS v2（17496 bytes，3133c501fc6534f1ce74a7e947784b6ec32dd8414b5b658d71a07397fc4fd65b）；v8（34469 bytes，5d174d83249f34ac3ad1a233b21a1582b98839082b9a02fc2c322a66a8434404）；v3（80639 bytes，6d97bb821798f9c66c189dce68993d083d517b849c0b3bebbdcaf0c001f347ff）；body v2 plan（572d3021052016f276cc8d7f25a513087fdc83185e563f4a272aa7f563bbc6c8）。领域 file_history.py、S2 s3_native_versions.py、S1 native_history_records.py 与 stable journal 的 hash 逐项核对 inventory。file_metadata.py 同样在已核 source pins 内，用于确认既有严格 metadata codec。

预算 owner 属 S4a：原 policy 可读性、重放全部 reservation、追加 RESERVED、旧 ref 正常成功的 COMPLETE。普通 replace_operation 永不改 read_attempts，保持 accepted bounded CAS 契约。S4b 承担 publication 的 COMPLETE+READ_VERIFIED 原子成功、typed FAILED、真实 guard/owner exit、SDK 调用链和当前配置接线。本 slice 不改 v8、wire/schema/enum、现有领域对象或 S2；不增加 public DTO、receipt、authority registry、generation 或能力令牌。

## 2. 唯一签名与真实对象

沿用 v8 的两个 storage 内部 seam，expected 的类型补全为既有领域对象；无 Path、调用者 policy、actual 标量、close_ok、owner_exited 等新参数：

~~~python
reserve_read(
    expected: NativeHistoryOperationV1,
    read_id: UUID,
    target_id: UUID | None,
    file_reference: NativeFileVersionReference | None,
    byte_length: int,
) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]

complete_read_after_success(
    expected: NativeHistoryOperationV1,
    read_id: UUID,
    budget: NativeReadBudget,
    reservation: NativeReadReservation,
    content: bytes,
) -> NativeHistoryOperationV1
~~~

NativeReadLimits 的顺序为 max_object_bytes、max_native_read_reservation_bytes、max_backend_attempts、max_read_chunk_bytes，四项都是 exact int 1..2^63-1。NativeReadReservation 仅 ordinal、reserved_bytes、byte_length；虽然可构造相同字段，NativeReadBudget.start 以原对象 identity 验证，字段相等不能替代发行身份。budget.reserve(L) 增加累计 reservation 和次数；start(token) 只能一次；observe(token,n) 计量已开始 token，n 必须 exact 非负 int。没有 refund，也没有公共实际字节查询或关闭证明。

S2 的真实函数为 read_native_version(client:S3Client,bucket:str,policy:NativeHistoryPolicy,expected:NativeVersionReadSpec,budget:NativeReadBudget,reservation:NativeReadReservation)->bytes。S4b 传当前已准入 client/P2 和 reserve_read 返回的原 min-budget/原 token；S2 自己 start/observe，绝不再 reserve。journal 不调用 start 新 token，不窥探或修改 budget._issued。历史重放产生的 token 只在私有局部变量存在，不返回、不送 SDK、不补 start/observe。

## 3. 共用准入、canonical CAS 与状态

同 store RLock 下先拒 poisoned/create_directories=False，后者均沿用 MIGRATION_REQUIRED。安全完整读取固定 operation，按其持久 policy_id/hash 从 S1 exact readback 原 P1；核 repository/store/endpoint/region/bucket 与 store、P2 绑定一致。不得用 expected 自带 policy 身份代替磁盘查证。P1 与旧 record 自身的历史 policy 可能不同，不强迫二者 policy_id 相同，后者同样由 S1 read_record/read_policy 核同 backend。

完整 canonical 磁盘 bytes 必须等于 encode(expected,P1)，缺失 NOT_FOUND，损坏 INVALID_RECORD，stale expected CONFLICT；不同内容不得覆盖。按 P1 先完整 codec/配对/预算合法性检查，不能局部找 attempt 后跳过。每次仅追加一个 RESERVED 或终结一个旧 ref RESERVED；operation/targets/deletes/manifest/assignment 及其它 attempts 全部不变。调用方 expected 即使是上次成功返回的值，也仍要与实际磁盘全字节比较。

候选收紧 B2（须 Root 在本计划审查确认）：两个写入口仅 OPEN；HALTED/ABORTED/METADATA_COMMITTED/CLEANUP_PENDING/DONE 都拒写，不把只读 DONE journal 改回活动 batch。任一 PUT_DISPATCHED/COPY_DISPATCHED 阻断新 reservation；旧 ref 成功写入时若 operation 已停止或状态发生其它变化，由完整 CAS 拒绝。publication reserve 仅允许已冻 OPEN 中的原 COPIED target，final_version_id 必须已持久，禁止 PREPARED/STAGED/READ_VERIFIED 等重复或过早读取。旧 ref reserve 可在合法未冻/已冻 OPEN 使用，但均须 §5 oracle。

候选收紧 B3：新 reserve 遇任何旧 RESERVED 或 FAILED 一律拒续写。该窄 slice 没有 owner-exit/fence 或失败分类实证，不能从 JSON 允许重试；FAILED 的 codec 合法性与新读取许可分别判断。正常串行完成的 COMPLETE 历史可继续追加。此拒绝不是删去 v8 的未来恢复路径，S4b 另冻结真实证据后才能开放。旧 RESERVED 的同实例正常完成仍可走 §6；不能通过新 reserve 复用其 read_id/token。纯 replay helper 仍覆盖所有 outcome，不能借 B3 漏算 RESERVED/FAILED。

## 4. 两次完整重放与新预留

步骤固定如下，全部通过且成功耐久之前，调用者拿不到 tuple/token。

1. 用 P1.read_limits 建空 B1，按持久 tuple 原顺序（不排序修复）遍历所有 attempts；ordinal 必须依次为1..N，read_id 为非 nil UUID 且本 operation 唯一。target_id/ref 恰选一。对每项调用 B1.reserve(reserved_bytes-1)，逐项核新 token ordinal/reserved_bytes 精确匹配。包含 RESERVED、FAILED、COMPLETE，全按原预留额扣除。累计不是 actual 总和，不因 EOF 少一字节退款。
2. 再建独立 Bmin：四项逐字段 min(P1.read_limits,P2.read_limits)。按同顺序重放全部旧 reservation，每项同样比 ordinal/amount；不得把 B1 直接交 P2 reader、只重放成功项、忽略旧大对象或把失败归零。P2 chunk cap 更小只影响今后分块，不改变旧 reservation；object/累计/次数更紧导致重放失败则拒新 GET。
3. 新 read_id 不得在历史出现，L 是 exact int（拒 bool），0<=L<=2^63-2，与 §5 record 或原 COPIED intent.byte_length 精确相等。Bmin.reserve(L) 是唯一新增发行，token.ordinal=N+1、reserved_bytes=L+1。失败不得部分追加；N+1、累计额、canonical文件/节点容量均检查 I64，不让 Python 大整数或裁剪掩盖 wire 越界。
4. 构造既有 NativeReadAttempt：ordinal=N+1、原 read_id、原 selector、L+1、RESERVED、actual_received_bytes=None。其它字段逐字段不变，完整 P1 encode→decode 自校验并冻结写入 bytes。新 min 约束不重写 operation 的 policy 引用，不更改历史 bytes 语义。
5. 依 §7 独立内部持久替换 primitive 完成 append；不能把 read_attempts 变化交给拒绝它的公开 replace_operation，也不能开放其任意 attempts mutation。仅在全部 fsync/readback/close 成功后登记 v8 要求的同 store 私有 (operation_id,read_id,budget,token) 身份及未终结状态，返回新 operation、Bmin、原 token。

纯算术用预先减法/除法检查避免溢出：amount=L+1<=I64，used<=max_total-amount，N<max_attempts。L=0 仍收费1，预留正数才可持久；L=I64、负数、float、bool拒。终态 actual 必须 exact int 0..reserved；COMPLETE 必须 actual=reserved-1，RESERVED 必须 null；null 不等于0。publication COMPLETE 与 READ_VERIFIED/RECORD_DURABLE 双向一对一沿用 codec，不以合成 wire 证明物理成功。

B1 失败说明 P1 历史不合法；Bmin 失败仅说明当前新 GET 不准入，CAPACITY，零新写/零 GET。只读 read_operation 继续按 P1，不调用 Bmin，不因 P2 缩小拒读旧合法 OPEN/DONE。B2/B3 同理仅收紧本次写许可，不能变成历史读取的新损坏规则。

## 5. 旧 ref 真实位置 oracle：实施前依赖 B1

事实缺口：stable journal 已有 _scan_initial_before 和严格 metadata scanner，但前者使用 self._current_policy，只返回存在性与 manifest，后者解析后不保留 ref 的逐位置投影。before_manifest 仅 relative_path/L/H；它本身不包含 metadata bytes，无法单凭 ref、record、manifest hash 证明 ref 曾在 before 出现。现有 reserve 签名也没有 caller path；不得加 evidence DTO 或“verified”布尔来填洞。

Root 指示下的可审候选为 owner 固定 before 来源重读：在真实外层 owner 锁内，仅选择已经冻结定义的 owner 路径；建议第一窄范围只核 workspace_root/portfolio/<operation.ticker>，且必须重扫整棵树得到与 before_target_exists、完整 before_manifest 逐项 exact 相等。这里绝不默认当前树就是 before：任何文件增删、L/H不同、额外业务空目录、路径/文件身份变化、不成功EOF/close都拒。若当前树已变化或 before 原 bytes 不再可取得，该候选拒新 GET，保留 journal，不能转而猜 staging/after、只验目标文件或扩大到 caller Path。

此候选允许“当前固定树被重新证明恰好等于原 before”这一较窄场景；不能覆盖所有 v8 恢复/候选计算，Root 须确认是否接受该拒绝面或先安排完整 before 来源 oracle。具体 scanner 改造与固定路径范围须单独冻结/审查，尚未实施，不可在预算代码内临时补出隐式 API。扫描采用原 operation P1 的 metadata caps（不是直接复用当前 P2 的 _scan_initial_before），安全目录闭包规则不弱化；同一次已核原 bytes 的读取进行 manifest 哈希与严格 codec 投影，避免先哈希再从不同打开读取投影的 TOCTOU。

定位使用 durable record 唯一 final_key 派生的 ticker/类别/document/filename；不是让 caller 另选位置。S1 read_record(reference) 返回完整 record，并验证 record hash、file_version_id/repository 与其历史 policy；缺 record/policy不发 GET。record 的 ticker 必须等于 operation.ticker；四类映射遵守 v8：filings/<doc>/meta.json、materials/<doc>/meta.json、filings/.rejections/<doc>/meta.json、processed/<doc>/tool_snapshot_meta.json。解析仅用已存在 decode_file_metadata 的 SOURCE/REJECTED/PROCESSED 模式，不把 ticker registry JSON 当文件 metadata。

source/rejected 对应 files[] 的唯一 filename 项必须原 native_history exact 等于请求 ref；URI逐字节为 s3://<record原policy.bucket>/<record.final_key>，非 null size/sha256/content_type 若有则分别等于 record L/H/MIME。缺失或 null 不补字段。processed 用 files 唯一 filename inventory 与 file_history[filename] exact ref，不能读取不存在的每项URI/L/H字段。同 ref 在其它位置出现不能替代正确位置；错误位置重复出现应按 v8 每次出现规则拒绝。只找到UUID、相同H、同document不同filename、跨类别/错bucket/key都不成立。

从 exact record 派生 NativeVersionReadSpec(final_key,final_version_id,raw_sha256,byte_length,retain_until)，caller L 只能等于该 record L；不是 caller 构造 spec 反向证明位置。publication 则从原 durable COPIED intent 派生 spec，不要求尚不存在的 publication record，也不套旧 ref before 规则。预算内部身份只关联此已核选择，不能赋予 tenant/producer/十shape authority。

## 6. 旧 ref COMPLETE 的一次性成功门

complete_read_after_success 只接受 target_id=None、file_reference非null、当前同 read_id 的 RESERVED/actual=None；publication selector 一律拒，即使传完美 bytes/token。store 私有项必须存在且 budget/token 是原对象，operation/read_id/ordinal/L+1/selector 与持久 attempt 一致，未消费；同字段新 token、新 budget、另一 store、fresh reload、旧终态和重复完成都拒。不能从 read_operation、反序列化、scan 或 caller 赋值补登记。私有项不是 remote receipt 或 owner 存活证明。

再次按同 ref exact读取 record/policy，确认与发行时派生 spec 同值；按 §5 在固定 before 来源重新核位置（本窄候选允许因此拒绝已变更树）。L/H来自 record，content 必须 bytes、len=L、SHA256=H，不接受 bytearray、stream、scalar实际数。新 operation只将该 attempt 改 COMPLETE/actual=L；不改 read_id/ordinal/ref/reserved、不退款，不改 target/state/record/metadata。先完整 encode→decode，再依 §7耐久；成功后移除/终结私有身份，第二次请求 CONFLICT，不作幂等成功或重发许可。

关键外部前提不可隐藏：S2 正常返回原 bytes 时已 exact VersionId GET、HTTP/headers、L、H、EOF probe、body和spool全部成功关闭。S4b必须在同真实 guard 中将这一正常返回的同一 bytes 原样直接传本入口；S4a 参数及 bytes 哈希无法独立证明 S2 调过、EOF/close或原 bytes身份来源。caller合成同字节通过局部L/H不等于真实成功，不能以本入口测试声称物理GET验收。新 S4a 不加 caller close_ok 或可伪造成功receipt来假装解决。

S2任意异常、取消、close失败、未正常返回，均不得调用 COMPLETE；保留 RESERVED/null，阻断当前 owner续行。当前S2会在部分失败（如过大chunk在observe前被拒）没有完整累计到私有计数；即使有值也缺资源关闭证明。不得读 _issued、异常文本、requested长度、spool大小、错误类型猜 actual_received_bytes，不得写 FAILED/0。typed FAILED必须S4b另冻S2及journal边界，要求同token、准确body返回字节、所有已出生资源成功close及唯一消费，缺任一则仍RESERVED。

时间门分层：预算本身没有时钟字段，不新增deadline或浮点时间预算；旧ref不重算recorded_at/retain_until，不把自然到期等同journal损坏或改走latest。S2实际精确版本/retention验证决定历史对象能否读取。publication成功及metadata发行的 now<retain_until 复核仍属v8/S4b，不能由reservation或旧ref COMPLETE替代。P1/P2四项min也不是更改retention/timeout或完整七字段逻辑预算的授权。

## 7. 耐久、响应未知、关闭与 poison

复用未来已验收 CAS 的固定目录安全写内核，但保留专用预算转移验证：锁内读取/完整expected比较、freeze更新bytes、安全同目录 O_EXCL 0600 temp、完整短写/flush/file fsync/成功close、temp inode与bytes复核、replace前再次核final完整expected及目录链、atomic replace、final inode/bytes readback、operations目录fsync与全部成功close，才返回。不得删除未知temp/旧证据，不绕过已有alias规则。RLock不证明跨进程原子CAS，S4b外层真实writer guard前提始终存在。

内存reserve先于持久append是临时计算；append之前的预检失败无新durable attempt，不能把临时token发出或作为重试身份。temp/write/fsync/close故障不发tuple；replace后任何readback/dir fsync/close故障为durability unknown，可能旧盘或新RESERVED，不能声称已预留/未预留、不能再次reserve或调用SDK。实例不可逆poison，私有身份失效，保留现场；重新实例化不产生旧token可消费资格。

append已耐久但响应丢失/登记前中断：磁盘可有RESERVED，调用者没有可用token，不得重构或重试同read_id。GET已成功但COMPLETE替换前中断：只留下RESERVED/null，不能根据内存bytes补成功。COMPLETE replace已执行但dir close失败：新磁盘可能COMPLETE，也不返回成功；poison并禁止二次终结。正常返回前必须消除所有可失败清理，内存登记/返回阶段异常也不允许旁路继续。

纯参数/状态/CAS冲突、min-cap拒绝且所有资源成功close，不必poison；I/O、关闭不确定、路径身份/内容损坏、候选写入开始后的失败均poison。所有后续预算写入口拒绝，不能写HALTED遮蔽前一个未知结果。控制流精确复用 _merge_cleanup_error：已有primary控制保留原对象；普通primary遇cleanup控制提升首个控制原对象；其它保留primary，无primary取cleanup。继续关闭全部已出生资源，覆盖 CancelledError/KeyboardInterrupt/SystemExit/GeneratorExit；不包装为普通OSError，不用finally覆盖identity。

固定ABI：格式/selector/bytes非法 INVALID_RECORD，容量 CAPACITY，缺journal/record/policy NOT_FOUND，stale/状态/重复read_id/已终结/身份错 CONFLICT，readonly/poison MIGRATION_REQUIRED；ordinary journal I/O沿用 OUTCOME_UNKNOWN。原NativeHistoryError保留，不新增enum或带对象路径、版本、内容的动态消息。oracle无法证明匹配before为CONFLICT；实际损坏/unsafe保持INVALID_RECORD并按上述poison，不吞异常自动改成“无ref”。

## 8. 必测清单与实际实施门

- 原P1合法OPEN/DONE在更小P2仍可读；P1自身非法的重复read_id、重复/缺口/逆序ordinal、非法nullable、actual bool/越界、COMPLETE不等L、target配对悬空拒绝。不能拿非法fixture代替状态拒绝。
- 双重重放记录所有调用参数/顺序，含RESERVED/FAILED/COMPLETE、L=0和大L；验证历史总额不退款。P2逐一收紧四项，object/total/attempt不可重放时零append/零SDK，chunk收紧兼容时返回预算逐字段min。B3阻断场景用helper验证重放，不能仅靠入口早拒假称已测。
- 新L exact/int边界/I64-1拒绝、L=0收费1、累加恰cap通过/多1失败、attempt恰cap与下一个拒绝；不存在/错target、未冻COPIED非法、publication其它state、重复read_id均拒。字段相等伪token、跨budget、二次start、二次reserve、恢复旧token均反例。
- B1 oracle完成后：固定树与整个before完全一致正例；同目标meta正确但其它文件变化、额外空业务目录、缺before文件、路径替换、短读/EOF/close失败均拒。四类位置、错doc/类别/filename/ref、错URI/bucket/key、非null L/H/MIME错配、processed合法空可选字段全部覆盖。
- S1 record缺失/错hash/错policy/backend、正确ref但before不出现、only UUID、record有但wrong ticker拒；record原policy不同于operation P1且同backend合法，不错误强制policy相同。oracle候选不回退staging/latest/任意Path。
- 旧ref同store同token正常bytes只终结一次；fresh store、same fields新token、wrongread_id、bytes短长错H、bytearray、publication COMPLETE、FAILED标量一概拒。S4a合成成功fixture仅证明局部门，S4b还必须测试真实S2原bytes调用链和publication原子配对。
- B2/B3全状态表和旧RESERVED/FAILED拒新写；历史只读不受影响。COMPLETE仅变一个attempt，replace_operation追加/改终态仍拒；同store并发第二个stale expected冲突；多进程不虚称线性化。
- temp/create/shortwrite/flush/fsync/close、replace前后、finalreadback、dirfsync/close、登记/响应丢失各故障窗。每窗核返回、磁盘可见旧新值、poison、私有项、SDK零调用/禁止继续、无退款与证据保留。
- 四种控制primary与ordinary/control cleanup组合、无primary先ordinary再两个control：原对象identity、首控制规则、继续close所有资源；控制异常不能产生成功tuple/COMPLETE。
- S4b后置测试：body部分字节后异常、oversize在observe前拒、EOF错误、body/spool分别/同时close失败、取消与close异常；未完成typed证据前始终RESERVED/null。真实owner-exit/fence前不重读；有证据后新ordinal仍付全额。publication必须同次写COMPLETE+READ_VERIFIED/candidate，不接受旧孤立COMPLETE。

实施顺序：body修复实际final disk冻结并独立A/B/Root通过；CAS实施验收并冻结；B1固定before oracle依赖先完成其独立计划/实现审查；本候选B2/B3由Root明确裁决；随后重新冻结实际journal/test及source pins、允许写路径、测试范围，再发预算handoff。不得拿本候选、inventory或先前CPU通过记录当当前code授权。预算将来的测试/静态/完整模块覆盖要求沿用v8，由新handoff固定；本文不运行产品tests/SDK/网络/credentials/commit。

未决：B1来源/拒绝范围及oracle实现是实际阻塞；B2仅OPEN写与B3无重试切片需独立审查确认。typedFAILED和真实guard仍缺但明确后置S4b，不阻止依赖齐备后的未激活局部primitive验收；不能因此宣称runtime可用。本文唯一create-once输出，不修改父plan、控制器、源码或其它证据。
