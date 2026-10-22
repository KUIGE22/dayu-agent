# S4a 读预算持久化窄契约候选 v3

状态：PLAN CANDIDATE，待独立A/B/Root审查，不是实施授权。当前before-ref oracle soleauthor源码gate不变；未读取可变隔离代码/test。CAS bounded subset已接受。before-ref oracle仅计划已接受，代码必须先实现、独立验收、实际final disk冻结后，预算才可能取得coder handoff。Root已确定B2/B3为下述候选切片解释；仍待本v3独立A/B/Root正式审查，不能以保守拒绝代替完整父目标。

v2修正v1两项已知错误：L=I64拒绝，L=I64-1在L+1及其他caps允许时合法；record不存在ticker字段，旧ref位置必须消费已审私有oracle的完整证据。v1/v2保留原样。v3仅按clarification handoff（4253B，SHA256 5c01daa77723c97f3ede41b3d3153c208e1a6547015385ea31033867d801f4d1）落实B-L1/B-L2/B-L3三项澄清，不改算法、签名或B2/B3。

## 1. 固定输入、核对与所有权

CONTROL=/Users/wsk/Documents/ChatGPT/投资agent；SOURCE=/Users/wsk/workspace/dayu-agent。已按当前CAS corrective freeze（SHA256 d468f89e0215a2d6e38be7244b4fe55eea7406f01cd06af55b07b76ff23689b8）的protected_source_pins重新读取原SOURCE并核byte/SHA一致。未读变化中的隔离 journal/test 或当前 A/B code findings。本轮只读已接受CAS稳定副本作为未来budget的基底依据；oracle变更后的真正budget输入仍须新final-disk freeze。

本次核对：budget v1 SHA e18e95d2403f668f7dbecfd84154c3f8e1f546eec9397ad2d34cc2f1a2548dea；oracle plan v1 SHA 622867b86a808acadf488ff85d7ce7ef2f5a508c8968964a0cc21372e5b46c31；其 acceptance SHA c5b95b933ea6b685e899a663a4ee389fc8307c5e4e87d8212c53cf5169f63354，状态NARROW_PLAN_ACCEPTED_ONLY、implementation_authorized=false。SOURCE v8/v3/domain/S1/S2使用原freeze已核pins。已接受CAS checkpoint为 docs/reviews/fins-native-file-history-S4a-CAS-subset-checkpoint-20261022-v1.json，5919B，SHA256 89f4acf97aebea97242cdc903bfcf0e5be81bcb72bc6195f0c1196397fdbdc12。其accepted-CAS-subset-v1稳定journal为122010B，SHA256 6bd9822ce941b7aefa5f834385d6fbad9b6d57d26baa844e8dce52c9fda1f880；稳定test为198052B，SHA256 f039e4ad9f717aa9fae0e75f587052ec7405d2afc834e0216c67b0111e32a432。已实际读取并核对checkpoint、freeze及两稳定副本，accepted CAS取代v2的candidate快照作为后续基底依据，不能外推完整S4a接受。

B-L3：v1 inventory交叉核对已被上述当前freeze exact source pins与本次实际重新核对替代；旧inventory只保留为历史追溯，不充当当前源码授权或最终磁盘证明。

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

同 store RLock 下先拒 poisoned/create_directories=False，两者均沿用 MIGRATION_REQUIRED。安全完整读取固定 operation，按其持久 policy_id/hash 从 S1 exact readback 原 P1；核 repository/store/endpoint/region/bucket 与 store、P2 绑定一致。不得用 expected 自带 policy 身份代替磁盘查证。P1 与旧 record 自身的历史 policy 可能不同，不强迫二者 policy_id 相同，后者同样由 S1 read_record/read_policy 核同 backend。

完整 canonical 磁盘 bytes 必须等于 encode(expected,P1)，缺失 NOT_FOUND，损坏 INVALID_RECORD，stale expected CONFLICT；不同内容不得覆盖。按 P1 先完整 codec/配对/预算合法性检查，不能局部找 attempt 后跳过。每次仅追加一个 RESERVED 或终结一个旧 ref RESERVED；operation/targets/deletes/manifest/assignment 及其它 attempts 全部不变。调用方 expected 即使是上次成功返回的值，也仍要与实际磁盘全字节比较。

### B2：Root已定的活动batch边界，待本v3正式审查

Root核v3:36、199、205及v8:23-25、43后接受：两个journal写入口仅服务OPEN活动batch；HALTED/ABORTED/METADATA_COMMITTED/CLEANUP_PENDING/DONE不由它们追加/终结attempt，历史read_operation仍按原P1。此规则不是普通历史GET的状态限制，不能要求所有历史读取先有OPEN batch。

v8要求DONE旧journal按P1可读、旧GET另过P1/P2 min；v3明确无active batch普通历史读取用本次读取budget，有actual同core batch读取旧published file才共用原batch journal/budget；显式历史ref读取不依赖current目录。Root明确普通无active batch历史读取走既有/后续S4b真实历史reader与一次host/历史P1-P2更紧预算，不依赖current树、不改DONE journal、不复活原operation、不重新发布。原完整ref、真实handle/name/位置上下文与独立来源准入仍必需，不能拿预算oracle返回record当普通历史读取权限。

活动batch不能借这条普通路径重置累计attempt/reservation。普通显式历史路径的当前/历史policy更紧caps、同token消费、current目录已删除仍可读精确版本、P2更紧拒GET、自然到期真实失败等仍需S4b完成并验证。本slice临时关闭DONE journal mutation不等于拒绝DONE版本的历史读取；它也不实现这些历史reader接线。

本slice状态门据此固定：publication reserve仅合法已冻OPEN原COPIED target，final_version_id已持久；拒PREPARED/STAGED/READ_VERIFIED等过早或重复读取。任一PUT_DISPATCHED/COPY_DISPATCHED阻断新reserve。旧ref在合法未冻/已冻OPEN使用§5 oracle。完成仍须OPEN及完整expected CAS，不改target/state。该选择不留coder临场裁决，不新增终态budget mutation seam。

### B3：Root已定的当前局部拒绝，保留真实恢复义务

Root接受当前未激活S4a局部写入口不凭JSON单独重试旧RESERVED/FAILED：新reserve遇任一旧RESERVED/FAILED即拒；同实例当前旧ref的正常成功完成仍可§6一次终结。纯重放helper仍处理全部outcome，任何项都收费，不可用早拒省略历史重放验证。

这不是全方案永久禁重试。v3/v8完整要求仍保留：原owner真实退出或实际同writer guard/fence已释放并完成恢复准入后，以全新read_id/ordinal/reservation重读同一已知版本，旧RESERVED维持null且全额扣账。该S4b路线尚未实现，未来独立冻结真实退出/guard接线及专用预算调用路径后开放；禁止用新store实例、超时、PID、JSON状态或caller布尔代替真实证据。本次不新增publicDTO/receipt、wire字段或registry。

FAILED合法wire也不证明可重试：v3已知hash/身份/关闭/取消/容量错误须HALTED且不自动重读，现有attempt无失败原因字段，不能由FAILED或actual=0猜类别。未来typedFAILED与真实失败分类由S4b负责；恢复不能绕过HALTED、未知PUT/COPY或其它阻断。必须补受准入新attempt的正例，当前拒绝测试不替代它。

B2/B3是Root已定候选范围解释，本文独立正式review仍未完成；只限当前写许可，不改codec，不将合法P1历史因P2缩限或slice收紧判为损坏，不产生本次实现授权。

## 4. 两次完整重放与新预留

B-L2：以下步骤1–5从原P1重放、min-budget重放、新reserve、构造/校验、CAS持久化到私有identity登记及返回，全部保持在同一store的一次不中断RLock内；中途不得释放再重获。旧ref COMPLETE的全部验证、oracle调用、CAS、私有identity终结及返回同样在该次不中断RLock内。它不替代S4b真实外层guard。全部通过且成功耐久之前，调用者拿不到tuple/token。

1. 用 P1.read_limits 建空 B1，按持久 tuple 原顺序（不排序修复）遍历所有 attempts；ordinal 必须依次为1..N，read_id 为非 nil UUID 且本 operation 唯一。target_id/ref 恰选一。对每项调用 B1.reserve(reserved_bytes-1)，逐项核新 token ordinal/reserved_bytes 精确匹配。包含 RESERVED、FAILED、COMPLETE，全按原预留额扣除。累计不是 actual 总和，不因 EOF 少一字节退款。
2. 再建独立 Bmin：四项逐字段 min(P1.read_limits,P2.read_limits)。按同顺序重放全部旧 reservation，每项同样比 ordinal/amount；不得把 B1 直接交 P2 reader、只重放成功项、忽略旧大对象或把失败归零。P2 chunk cap 更小只影响今后分块，不改变旧 reservation；object/累计/次数更紧导致重放失败则拒新 GET。
3. 新 read_id 不得在历史出现，L 是 exact int（拒 bool），0<=L<=2^63-2，与 §5 record 或原 COPIED intent.byte_length 精确相等。Bmin.reserve(L) 是唯一新增发行，token.ordinal=N+1、reserved_bytes=L+1。失败不得部分追加；N+1、累计额、canonical文件/节点容量均检查 I64，不让 Python 大整数或裁剪掩盖 wire 越界。
4. 构造既有 NativeReadAttempt：ordinal=N+1、原 read_id、原 selector、L+1、RESERVED、actual_received_bytes=None。其它字段逐字段不变，完整 P1 encode→decode 自校验并冻结写入 bytes。新 min 约束不重写 operation 的 policy 引用，不更改历史 bytes 语义。
5. 依 §7 独立内部持久替换 primitive 完成 append；不能把 read_attempts 变化交给拒绝它的公开 replace_operation，也不能开放其任意 attempts mutation。仅在全部 fsync/readback/close 成功后登记 v8 要求的同 store 私有 (operation_id,read_id,budget,token) 身份及未终结状态，返回新 operation、Bmin、原 token。

纯算术用预先减法/除法检查避免溢出：amount=L+1<=I64，used<=max_total-amount，N<max_attempts。L=0 仍收费1，预留正数才可持久；L=I64、负数、float、bool拒。终态 actual 必须 exact int 0..reserved；COMPLETE 必须 actual=reserved-1，RESERVED 必须 null；null 不等于0。publication COMPLETE 与 READ_VERIFIED/RECORD_DURABLE 双向一对一沿用 codec，不以合成 wire 证明物理成功。

B1 失败说明 P1 历史不合法；Bmin 失败仅说明当前新 GET 不准入，CAPACITY，零新写/零 GET。只读 read_operation 继续按 P1，不调用 Bmin，不因 P2 缩小拒读旧合法 OPEN/DONE。B2/B3 同理仅收紧本次写许可，不能变成历史读取的新损坏规则。

## 5. 直接消费已审 before-ref oracle，不重复建证明

B1位置设计已获plan-only接受，代码尚未接受。预算入口仅在已接受实际实现上调用 NativeHistoryJournalStore._read_before_reference(expected:NativeHistoryOperationV1,reference:NativeFileVersionReference)->NativeFileVersionRecordV1。它不接受caller位置/bytes/policy/可信布尔，返回既有真实record；不能在预算内部另造简化ref+record gate、重复投影或evidence DTO。

该私有依赖的完整责任不可删减：原operation P1 caps；owner固定workspace/portfolio/<ticker>整树存在性、完整before_manifest exact L/H/EOF/close、目录闭包/全部文件复核；同次raw生成hash与strictmetadata投影；所有nonnull旧ref的每次出现按S1 record和各自原policy核四类精确final_key/name、source/rejected canonicalURI及非null可选L/H/MIME，processed仅inventory/file_history。ticker registry等只按raw manifest计入；合法portfolio权限不套history0700/0600。参照已接受oracle原文，不在本计划复制另一算法。

预算需同一store RLock和真实外层owner范围直接调用，不能拿以前返回record缓存替代本次oracle。record没有ticker或location_kind属性：位置已经由oracle比较完整final_key与真实metadata路径证明，预算不得写record.ticker之类假字段。record历史policy可与operation P1不同，但须同repository/store/backend；oracle负责完整S1查验，不强迫policy_id相等。

从返回record的真实字段构造 NativeVersionReadSpec(final_key,final_version_id,raw_sha256,byte_length,retain_until)，caller byte_length必须等于record.byte_length。它只绑定位置和持久内容身份，不是GET/EOF/资源关闭/tenant证明。publication selector从原durable COPIED intent派生spec，不查尚未发布record，也不走旧ref oracle。

oracle已经接受的保守来源范围不扩大：current树只有被重新证明exact-before才可使用，已变化/原bytes不可得就拒，无staging/after/callerPath回退。接受该范围不关闭完整恢复来源，也不改变无active-batch显式历史读取不依赖current目录的父要求；后者由B2历史reader路径承担，不在这里误用oracle。该依赖的任何失败阻止reserve/GET；不能为赶budget实施临时插stub或只核目标文件。

## 6. 旧 ref COMPLETE 的一次性成功门

complete_read_after_success 只接受 target_id=None、file_reference非null、当前同 read_id 的 RESERVED/actual=None；publication selector 一律拒，即使传完美 bytes/token。store 私有项必须存在且 budget/token 是原对象，operation/read_id/ordinal/L+1/selector 与持久 attempt 一致，未消费；同字段新 token、新 budget、另一 store、fresh reload、旧终态和重复完成都拒。不能从 read_operation、反序列化、scan 或 caller 赋值补登记。私有项不是 remote receipt 或 owner 存活证明。

再次调用§5已接受实现的私有oracle取得同ref真实record，确认与发行时派生spec同值；不得复用过去的oracle成功或另实现简化投影。L/H来自 record，content 必须 bytes、len=L、SHA256=H，不接受 bytearray、stream、scalar实际数。新 operation只将该 attempt 改 COMPLETE/actual=L；不改 read_id/ordinal/ref/reserved、不退款，不改 target/state/record/metadata。先完整 encode→decode，再依 §7耐久；成功后移除/终结私有身份，第二次请求 CONFLICT，不作幂等成功或重发许可。

关键外部前提不可隐藏：S2 正常返回原 bytes 时已 exact VersionId GET、HTTP/headers、L、H、EOF probe、body和spool全部成功关闭。S4b必须在同真实 guard 中将这一正常返回的同一 bytes 原样直接传本入口；S4a 参数及 bytes 哈希无法独立证明 S2 调过、EOF/close或原 bytes身份来源。caller合成同字节通过局部L/H不等于真实成功，不能以本入口测试声称物理GET验收。新 S4a 不加 caller close_ok 或可伪造成功receipt来假装解决。

S2任意异常、取消、close失败、未正常返回，均不得调用 COMPLETE；保留 RESERVED/null，阻断当前 owner续行。当前S2会在部分失败（如过大chunk在observe前被拒）没有完整累计到私有计数；即使有值也缺资源关闭证明。不得读 _issued、异常文本、requested长度、spool大小、错误类型猜 actual_received_bytes，不得写 FAILED/0。typed FAILED必须S4b另冻S2及journal边界，要求同token、准确body返回字节、所有已出生资源成功close及唯一消费，缺任一则仍RESERVED。

时间门分层：预算本身没有时钟字段，不新增deadline或浮点时间预算；旧ref不重算recorded_at/retain_until，不把自然到期等同journal损坏或改走latest。S2实际精确版本/retention验证决定历史对象能否读取。publication成功及metadata发行的 now<retain_until 复核仍属v8/S4b，不能由reservation或旧ref COMPLETE替代。P1/P2四项min也不是更改retention/timeout或完整七字段逻辑预算的授权。

## 7. 耐久、响应未知、关闭与 poison

B-L1：已接受CAS稳定journal存在私有 _replace_cas_bytes(path,expected_raw,updated_raw,current_stat,directory_fd)->None，目录成功close由外层承担。其checkpoint与源码pins见§1；_merge_cleanup_error在此前body/CAS中的优先级未改变，本次直接核已接受CAS实现。后续预算以actual accepted CAS加已接受oracle的重新冻结最终源码为输入，并按当时真实签名复核，不再以候选快照充当kernel授权。保留专用预算转移验证：锁内读取/完整expected比较、freeze更新bytes、安全同目录 O_EXCL 0600 temp、完整短写/flush/file fsync/成功close、temp inode与bytes复核、replace前再次核final完整expected及目录链、atomic replace、final inode/bytes readback、operations目录fsync与全部成功close，才返回。不得删除未知temp/旧证据，不绕过已有alias规则。RLock不证明跨进程原子CAS，S4b外层真实writer guard前提始终存在。

内存reserve先于持久append是临时计算；append之前的预检失败无新durable attempt，不能把临时token发出或作为重试身份。temp/write/fsync/close故障不发tuple；replace后任何readback/dir fsync/close故障为durability unknown，可能旧盘或新RESERVED，不能声称已预留/未预留、不能再次reserve或调用SDK。实例不可逆poison，私有身份失效，保留现场；重新实例化不产生旧token可消费资格。

append已耐久但响应丢失/登记前中断：磁盘可有RESERVED，调用者没有可用token，不得重构或重试同read_id。GET已成功但COMPLETE替换前中断：只留下RESERVED/null，不能根据内存bytes补成功。COMPLETE replace已执行但dir close失败：新磁盘可能COMPLETE，也不返回成功；poison并禁止二次终结。正常返回前必须消除所有可失败清理，内存登记/返回阶段异常也不允许旁路继续。

纯参数/状态/CAS冲突、min-cap拒绝且所有资源成功close，不必poison；I/O、关闭不确定、路径身份/内容损坏、候选写入开始后的失败均poison。所有后续预算写入口拒绝，不能写HALTED遮蔽前一个未知结果。控制流精确复用 _merge_cleanup_error：已有primary控制保留原对象；普通primary遇cleanup控制提升首个控制原对象；其它保留primary，无primary取cleanup。继续关闭全部已出生资源，覆盖 CancelledError/KeyboardInterrupt/SystemExit/GeneratorExit；不包装为普通OSError，不用finally覆盖identity。

固定ABI：格式/selector/bytes非法 INVALID_RECORD，容量 CAPACITY，缺journal/record/policy NOT_FOUND，stale/状态/重复read_id/已终结/身份错 CONFLICT，readonly/poison MIGRATION_REQUIRED；ordinary journal I/O沿用 OUTCOME_UNKNOWN。原NativeHistoryError保留，不新增enum或带对象路径、版本、内容的动态消息。oracle无法证明匹配before为CONFLICT；实际损坏/unsafe保持INVALID_RECORD并按上述poison，不吞异常自动改成“无ref”。

## 8. 必测清单与实际实施门

- 原P1合法OPEN/DONE在更小P2仍可读；P1自身非法的重复read_id、重复/缺口/逆序ordinal、非法nullable、actual bool/越界、COMPLETE不等L、target配对悬空拒绝。不能拿非法fixture代替状态拒绝。
- 双重重放记录所有调用参数/顺序，含RESERVED/FAILED/COMPLETE、L=0和大L；验证历史总额不退款。P2逐一收紧四项，object/total/attempt不可重放时零append/零SDK，chunk收紧兼容时返回预算逐字段min。B3阻断场景用helper验证重放，不能仅靠入口早拒假称已测。
- 新L exact/int边界：设I64=2^63-1，L=I64拒绝；L=I64-1在object cap、L+1=I64和累计/次数caps允许时通过（纯算术，不分配超大bytes）、L=0收费1、累加恰cap通过/多1失败、attempt恰cap与下一个拒绝；不存在/错target、未冻COPIED非法、publication其它state、重复read_id均拒。字段相等伪token、跨budget、二次start、二次reserve、恢复旧token均反例。
- 已接受oracle代码完成后，仅测预算集成调用及拒绝传播，oracle原反例不另写第二套投影：固定树与整个before完全一致正例；同目标meta正确但其它文件变化、额外空业务目录、缺before文件、路径替换、短读/EOF/close失败均拒。四类位置、错doc/类别/filename/ref、错URI/bucket/key、非null L/H/MIME错配、processed合法空可选字段全部覆盖。
- S1 record缺失/错hash/错policy/backend、正确ref但before不出现、only UUID、record有但wrong ticker拒；record原policy不同于operation P1且同backend合法，不错误强制policy相同。oracle候选不回退staging/latest/任意Path。
- 旧ref同store同token正常bytes只终结一次；fresh store、same fields新token、wrongread_id、bytes短长错H、bytearray、publication COMPLETE、FAILED标量一概拒。S4a合成成功fixture仅证明局部门，S4b还必须测试真实S2原bytes调用链和publication原子配对。
- B2/B3按上述Root已定候选局部状态表测试，并分别保留未实现的父义务：DONE来源普通/显式历史GET，旧owner真实退出后全额重放并新增ordinal。临时拒绝测试不能替代这些恢复正例；历史只读不受影响。COMPLETE仅变一个attempt，replace_operation追加/改终态仍拒；同store并发第二个stale expected冲突；多进程不虚称线性化。
- temp/create/shortwrite/flush/fsync/close、replace前后、finalreadback、dirfsync/close、登记/响应丢失各故障窗。每窗核返回、磁盘可见旧新值、poison、私有项、SDK零调用/禁止继续、无退款与证据保留。
- 四种控制primary与ordinary/control cleanup组合、无primary先ordinary再两个control：原对象identity、首控制规则、继续close所有资源；控制异常不能产生成功tuple/COMPLETE。
- S4b后置测试：body部分字节后异常、oversize在observe前拒、EOF错误、body/spool分别/同时close失败、取消与close异常；未完成typed证据前始终RESERVED/null。真实owner-exit/fence前不重读；有证据后新ordinal仍付全额。publication必须同次写COMPLETE+READ_VERIFIED/candidate，不接受旧孤立COMPLETE。

实施顺序：CAS bounded subset已接受；oracle计划已接受，但须其代码另获独立A/B/Root验收；本v3独立计划审查核实Root已定B2/B3范围及后置义务；再冻结实际journal/test、source pins、写allowlist、验证范围并发预算handoff。当前文档不改变oracle soleauthor源码权限，不运行产品tests/SDK/网络/credentials/commit。

剩余依赖：oracle实现尚待验收，已接受CAS加oracle后的actual final disk仍须作为预算输入新冻结；Root已定B2/B3候选范围仍待本v3正式独立审查，DONE普通历史reader及真实退出后新attempt恢复仍为S4b未实现义务。typedFAILED/guard仍属S4b，不能用异常计数、caller标量或新store证明。未完成这些不声称完整S4a/S4b、runtime或业务闭环接受；本轮唯一create-once此v3文档，不修改v1/oracle/源码/父plan/控制器。

本地未激活S4a预算handoff的代码依赖是actual CAS与oracle分别独立接受及新freeze（并完成本文计划审查）；S4b物理guard、普通历史reader、真实退出恢复、typedFAILED仍是完整父目标的后续义务，不被误列为此局部预算代码的全部先决条件。
