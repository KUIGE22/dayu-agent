# Fins 原生文件历史版本：完整实施计划 v1

## 0. Gate、目标与原业务范围

- Work unit：FINS_NATIVE_FILE_HISTORY。Gate=plan candidate，尚未通过review/accepted-plan-commit；不允许implementation agent自行提前编码。
- Controller/plan author=Root；独立review A/B；通过后由快速模型实现，Root复现/裁决与最终验证。使用Gateflow；用户已明确Root规划/审核、普通编码用快速模型并持续授权，不再请求同一授权。
- 本单元的实际交付是一个贯通真实Fins调用链的能力：**原生COPY结果 → 一次发行的持久文件版本记录 → 元数据引用 → fresh repository reload → 按原VersionId完整有界读取**，并包含故障/恢复/迁移/生命周期。
- 这是原“不可变数据→研究→提案→模拟账本→收益风险成本→人工决策”必需的数据层实现，原目标、十shape完整递归、88表/full-N/64/三臂不缩减。本单元不把文件版本记录当量化ResourceObject的tenant mapping、producer/profile/trust/receipt或O02权限；这些量化准入仍是后续完整source/SQL/锁单元的阻塞门槛。
- 本单元可以独立证明物理文件历史复读，不能声称quant source accepted或business loop accepted。既有普通Fins模式不具有新历史保证；quant路线不得fallback到它。
- 基线：repo=/Users/wsk/workspace/dayu-agent，branch=codex/fact-promotion-auth，HEAD=27a1d13bdd680b9a050db5f2dff0cc0e2ec5d5dd；已有50 tracked unstaged/44 untracked，index当前无staged。必须保护原有改动及unknown root_supervisor材料。源码pins见末节；允许修改只限本计划列出的本单元增量。

## 1. 已完成的来源事实与具体决策

原有限规则v7510/v7512已双审。实际stage返回final URI时还没有final版本；PUT/COPY响应被丢弃；journal没有版本号、HEAD sha/size恢复不证明原版本；files[]和journal会覆盖/清理。现有atomic JSON helper是replace，不是create-once。SourceSync connector中可从owner限定的execution_snapshot.binding.tenant_id取得tenant，但传给Fins时丢弃；Principal认证生产者仍OPEN，不能从ticker猜tenant。

**选定实现边界**：保持Fins当前workspace公共仓储性质，在既有Fins storage owner内新增原生历史记录；workspace/repository/storage binding是部署身份，不是tenant认证。量化原K→此记录的绑定须由后续已认证tenant/route owner完成。本单元不改EvidenceLocatorV1、P04 wire、QP、量化schema或经济算法，不生成新PG表/owner、不暴露新Agent tool/HTTP route。

**选定保留机制**：新历史模式只使用显式目标版本的S3 versioning+Object Lock COMPLIANCE固定retain-until；不修改既有bucket的versioning/lock/lifecycle配置，只探测并要求已具备。保留期是独立部署必填值，不提供生产默认。Object Lock保护的是具体版本，不能用其证明current key不可变化；S3允许新版本和delete marker，而已保护版本仍按VersionId读取。[AWS Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)

**选定未知写入结果**：没有可证VersionId的PUT/COPY结果进入HALTED，保留本地原bytes/journal/远端对象；不以HEAD/list/marker恢复，不自动重发。已持久捕获版本的阶段可以精确重读/恢复。停止状态是此版明确错误语义，不能伪成功、换原版本或把它当量化absence。解除HALTED的操作协议不在本版自动化范围，禁止直接编辑journal作为正常恢复。

## 2. 新类型与精确记录格式

新纯领域模块 `dayu/fins/domain/file_history.py`，不依赖storage/service/investment。所有新增类/函数完整中文docstring，严格类型，禁止Any/object/cast/type-ignore。以下类型各有单一职责，不合成通用上下文bag。

### 2.1 NativeFileVersionReference

frozen/slots dataclass，字段仅 `repository_id:UUID`、`file_version_id:UUID`、`record_sha256:str`。UUID严格canonical非nil，SHA小写64hex。它是无路径定位数据，不是授权capability。文件meta中的新 `native_history` 字段为该reference或null；不允许只有UUID或只有hash。

### 2.2 NativeReadLimits / NativeReadBudget

NativeReadLimits字段精确为 `max_object_bytes:int`、`max_native_read_reservation_bytes:int`、`max_backend_attempts:int`、`max_read_chunk_bytes:int`；均exact int、1..2^63-1、无默认。它们只实现v7510物理读取部分，**不能替代量化七字段全操作逻辑预算**。NativeReadBudget持不可变limits及已保留bytes/attempts；`reserve(byte_length)`原子检查L<=object cap、L+1无溢出、attempts+1和累计L+1不超限后增加，永不退款。`observe(n)`累计实际body返回字节，不冒充reserved bytes；不得超过已保留范围。

batch读取的每次reservation必须先追加到native journal再GET，不能仅保存在内存。操作journal的 `read_attempts` 为连续ordinal列表，entry精确含 `ordinal:int,target_id:UUID,reserved_bytes:int,outcome:RESERVED|COMPLETE|FAILED,actual_received_bytes:int|null`；reserved_bytes固定为原L+1。COMPLETE/FAILED在本次实际资源关闭后保存实际返回数，进程中断的RESERVED保留actual=null，不能当零或声称精确实际下载量。恢复从完整列表重建累计reservation/attempt，不退款；对在途旧readonly GET只能在原owner已真实退出或同一writer guard/fence证明已释放后，以新reservation重读同一已知版本，且受原总cap约束。已知hash/身份/关闭/取消/容量错误HALTED，不自动重读；readonly进程崩溃时的未知观测不证明旧attempt成功。

普通Fins Source.open每次构建一个由host policy得来的本次读取budget；publisher在整个batch共用一个budget；未来量化graph adapter必须把同一个物理budget作为其全操作七字段预算的组成部分传入，不得逐page/64/source重置。此版不实现缓存或十shape graph verifier，也不宣称上述普通open是量化完整budget。

### 2.3 NativeHistoryPolicy

frozen/slots字段：`repository_id:UUID`、`store_id:UUID`、`policy_id:UUID`、`endpoint_url:str`、`region:str`、`bucket:str`、`retention_seconds:int`、`connect_timeout_seconds:float`、`read_timeout_seconds:float`、`max_operation_targets:int`、`read_limits:NativeReadLimits`。复用现有S3 settings的endpoint/region/bucket验证语义；identity三UUID非nil；数字拒bool、有限正数、retention加法不得超过datetime域；max_operation_targets限制publish+delete总数且不超过max_backend_attempts。policy不含凭证值/环境变量值；原S3 credentials custody不变。凭证可以轮换，endpoint/region/bucket/store绑定不能在同policy_id下改变。policy canonical bytes/hash必须持久保留供历史记录验证。

### 2.4 NativeFileVersionRecordV1

canonical UTF8 JSON，exact keys（全部必需，nullable只用于content_type）：

```
schema = "dayu.fins.native-file-version"
version = 1
repository_id: UUID
store_id: UUID
policy_id: UUID
policy_sha256: H
file_version_id: UUID
operation_id: canonical existing batch token id
final_key: validated canonical S3 key
staging_key: validated canonical S3 key in this operation namespace
staging_version_id: opaque native version string
final_version_id: opaque native version string
raw_sha256: H
byte_length: exact int in 0..2^63-2
content_type: nonempty UTF8 string <=1024 bytes | null
recorded_at: UTC timestamp YYYY-MM-DDTHH:MM:SS.ffffffZ
retain_until: same UTC timestamp format
retention_mode = "COMPLIANCE"
```

UUID JSON表示为canonical lowercase hyphen字符串；opaque version保持原UTF8字节，不trim、不NFC、不按hash解释，非空且不等于literal "null"、UTF8<=1024 bytes。S3版本号是opaque UTF8字符串，不是object_version整数。[AWS version IDs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html)

existing batch token id精确为现有生成器uuid4().hex的32位lowercase hex；staging_key精确为 `.dayu-staging/native/<operation_id>/<target_uuid>/<raw_sha256>`。final_key必须是原owner的4段 `ticker/(filings|materials|processed)/document_id/filename`，每段使用已有对应normalizer，且完整UTF8<=1024 bytes，不接受临时prefix或推测其它布局。

canonical编码：sort_keys=True，ensure_ascii=False，separators=(',',':')，allow_nan=False，无尾换行。decoder先检查<=65536 bytes、只允许一个顶层object且值只能是此表primitive（policy另有exact read_limits object），拒duplicate/missing/unknown keys/NaN/Infinity/bool-as-int/浮点整数/非法UTF8/trailing/reencode不等。使用Fins已有JsonValue类型与明确typed校验，不能把json.loads的任意树当domain evidence。

`record_sha256 = SHA256(b"dayu.fins.native-file-version.record.v1\0" + canonical_record_bytes)`；policy hash使用独立域 `b"dayu.fins.native-file-version.policy.v1\0"`。两者不等于raw content SHA、receipt SHA或量化root，不改原hash preimage。recorded_at/retain_until/file_version_id在首次intent确定，重放不重算。原量化ResourceObject五字段K没有在此记录里被重新分配或简化。

### 2.5 原生RPC返回类型

`StagedNativeObject`为frozen/slots，字段精确 `staging_key:str,version_id:str,raw_sha256:str,byte_length:int`；`CopiedNativeObject`字段精确 `final_key:str,version_id:str,copy_source_version_id:str`。key/L/H来自精确原request，version字段来自该实际SDK成功响应，完整校验后返回；它们是未升级为来源authority的物理结果，真实caller必须消费到journal/record/metadata。`NativeHistoryConflict`是NativeHistoryError(CONFLICT)的具体子类；所有其余错误按第8节枚举，不需实现者另发明错误ABI。

## 3. 真实持久owner、位置与create-once

owner=FsStorageCore同一workspace仓储集合，不能经DocumentMeta arbitrary dict或外部caller factory写history。固定root：

`<workspace>/.dayu/fins_history/v1/<repository_uuid>/`

- `policies/<policy_uuid>.json`：create-once canonical policy；
- `records/<file_version_uuid>.json`：create-once canonical record；
- `operations/<batch_token_id>.json`：只供该native模式的可变恢复journal；
- `operations/<batch_token_id>/<target_uuid>.body`：在首次PUT前已完整有界读取、SHA/长度核定、fsync+成功关闭的原始候选bytes。

所有路径只由固定root+严格UUID/token生成，不接body URL/path；目录0700、文件0600，拒symlink与非当前进程UID owner的已有history路径，拒repository/store/policy身份冲突。workspace管理员/运行进程为信任边界；本地文件hash不构成外部来源签名。source reset/delete、ticker备份/目录swap不覆盖该root。

新增 `native_history_records.py`：私有typed `publish_policy_once`、`publish_record_once`、`read_policy`、`read_record`。create-once实现同目录temp写完整canonical bytes→flush/fsync→成功close→原子hard-link到final（存在则有界完整读取并逐byte相等才idempotent）→parent dir fsync+close→移除temp并再次dir fsync。任何步骤失败不返回成功；link后不确定时保留final/temp及journal candidate供精确重查，不能覆盖final。读用O_NOFOLLOW、stat regular file/UID、最多65536+1 bytes完整EOF+close；本环境要求支持hardlink/目录fsync的本地POSIX文件系统，不支持则在启动准入阶段报错，不退回replace。

record与policy first-write胜出，冲突稳定NativeHistoryConflict；同UUID但任何字段不同不覆写、不删除旧记录、不选择latest。全部record bytes候选先在journal中持久保留，所以create/fsync模糊可在重启后用原bytes做exact readback与dir fsync；不得重新选VersionId。新记录可在FS metadata commit前存在，但尚未出现在committed files[]时不表示source/O02已发布。

## 4. 部署装配与客户端生命周期

新增 `native_history_settings.py` 的 `load_native_history_policy(env:Mapping[str,str], s3:S3StorageSettings)->NativeHistoryPolicy|None`。固定环境变量名 `DAYU_FINS_NATIVE_HISTORY`；缺失/空表示普通Fins模式，非空必须strict JSON、精确identity/retention/timeouts/targetcap/read_limits字段，endpoint/region/bucket从同一已验证S3 settings复制，不由body重复提供。无生产数字默认，不向PlatformSettings新增quant profile字段。

启用native history必须已有S3 store；非S3或disabled/development平台配了此值即启动配置错误，不静默忽略。直接repository/native integration fixtures可显式注入policy以测试，不是production authority。此环境变量是物理Fins部署配置，不能当可信tenant/历史producer/caps registry或P04认证。

在 `_build_s3_store_from_settings` 中：strict settings/policy解析先于workspace/PG/Host副作用；构造store→coordinator.s3先接管→`store.configure_native_history(policy)`→head/versioning/ObjectLock准入→writer lease→同一repository_set/core。configure创建独立native boto client，`Config(retries={"total_max_attempts":1,"mode":"standard"}, connect_timeout=...,read_timeout=...)`；既有普通client重试行为不变。native所有PUT/COPY/GET/HEAD只走此client，不支持ambient credentials/session/caller client。

`build_fs_repository_set`明确新增 `native_history_policy:NativeHistoryPolicy|None`、`native_writer_lease:WriterLease|None` 参数；与已有repository_set复用互斥检查相同：复用set时不得再传store/policy/lease。写模式native policy存在必须持同一actual WriterLease；read-only create_directories=False不要求writer lease，但不允许mutation。Host把已取得的同一lease传入core，不能造另一个PID/布尔token替代。

WriterLease新增 `native_operation()` contextmanager：用已有_release_lock包住一次实际native mutation/dispatch→结果持久化/commit；进入前检查未开始close、未unlock/close-complete/indeterminate且原锁流live，退出必归还。close从其它线程等待guard结束；同线程在guard内部close必须拒绝，不能借RLock重入提前unlock。新增close-started与guard-depth仅用于该实际lease生命周期，非tenant/auth capability。每次stage及整个commit持guard；guard失效后禁止任何结果回调再写journal或FS。保留现有lease安全失败/重试状态，不重写为新supervisor框架。

准入只读GetBucketVersioning==Enabled、GetObjectLockConfiguration==Enabled，并验证endpoint/region/bucket与policy绑定；不自动开启versioning/ObjectLock，不延长生产bucket默认策略。实际COMPLIANCE到期回读在每个版本发行时验证。S3-compatible服务只有通过本单元实际native lane才可声称其测试能力，不能把SDK stub支持当部署证明。

此native backend只做现有单PUT/单COPY支持范围，configure在任何RPC前要求policy.max_object_bytes不超过现有单对象5GiB常量；不偷偷切multipart或分片。超范围容量失败，不裁剪源集合；原量化wire的I64域及全布局要求不因此收窄为该backend常量。

`S3FileStore.close()`必须释放同一实例普通/native两个实际client；第二client出生失败时coordinator仍持store。所有close路径保留原控制流异常、同时尝试未完成的client清理、固定safe notes，不能一个close抛错就漏另一个、不能把失败释放状态推断成功。PreparedHostRuntimeDependencies和StartupCleanupCoordinator既有owner与关停顺序不重写。

## 5. Native S3明确API与I/O

保留普通FileStore/StagedFileStoreProtocol的现有六方法/当前模式；新增窄 `NativeVersionedFileStoreProtocol`（与普通协议独立、无通用execute）。S3FileStore实现并由Fs core仅在policy存在时使用；结构类型检查本身不授予history准入，policy必须精确匹配已配置native client。

新增typed方法：

- `put_native_staging(intent:NativePublishIntent, body:BinaryIO)->StagedNativeObject`：调用一次PUT，指定预定staging key、COMPLIANCE及retain_until，`ChecksumAlgorithm="SHA256"`和原SHA的base64 checksum；caller stream为已经冻结、可重读的本地原body，PUT前再有界核L/H/EOF/close。返回仅该实际staging VersionId；缺失/null/错响应均失败。
- `copy_native_final(intent, staged)->CopiedNativeObject`：COPY明确CopySource Bucket/Key/**VersionId=staged.version_id**、原final key、原content_type和metadata（保留dayu-sha256），显式COMPLIANCE/retain_until；只一次RPC。完整SDK响应、HTTP200、目标VersionId、CopySourceVersionId与原staged相等均必需；200嵌入错误由SDK异常处理，不用状态码替代完整响应。[AWS CopyObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html)
- `read_native_version(record, *, budget:NativeReadBudget)->bytes`：reserve L+1在GET/分配spool前；GET精确VersionId，无Range/PartNumber/解压转码；Body一取得立即finally保护。读body前核HTTP200、响应VersionId、exact ContentLength=L、无ContentRange/DeleteMarker、ObjectLockMode=COMPLIANCE且实际retention>=record.retain_until（延长允许，缩短拒绝）。按n=min(chunk,remaining L)短读推进、恰L后单次read(1)==EOF；实际bytes计量，SHA对独立record.rawSHA，所有Body/spool/临时资源close后返回不可变bytes。L=0在物理层可按EOF验证，不推导任何TREE/PAGED/SINGLE语义许可。所有原v7510成功/异常优先级不退化。

版本令牌不从ETag/HEAD latest/staging path猜测；record lookup先于实际读取。过期/不可读/权限/retention不符均失败，不重COPY、不用current key。新scope仅物理字节；完整原producer/tenant/profile/十shape证明仍在后续owner验证，返回bytes不具该authority。

## 6. Intent、操作journal与具体状态机

native journal为新精确schema `dayu.fins.native-history-operation,version=1`，只写operations命名空间。普通remote_ops journal格式与当前模式语义保持独立；同batch只由一个模式owner管理，不同时写两种remote journal（已有FS方向journal仍保留）。stage调用按现有pipeline逐项新增intent；**完整targets集合在commit开始、第一次final COPY之前冻结**，按final_key排序，上限host policy；不是在尚不知道全部文件时伪称已经全量冻结。冻后不得新增/删除target；不因额度缩成前缀。

operation字段：schema/version、operation_id、ticker、repository_id/store_id、policy_id/policy_sha、created_at、state、targets_frozen:bool、targets（完整有序NativePublishIntent列表）、delete_targets（原typed预期sha/size/current操作删除意图）、read_attempts（2.2的完整reservation列表），无caller自定schema。state闭合 `OPEN|ABORTED|METADATA_COMMITTED|CLEANUP_PENDING|DONE|HALTED`。

NativePublishIntent精确字段：target_id UUID（首次分配）、file_version_id UUID（首次分配）、final_key、staging_key、raw_sha256、byte_length、content_type、metadata:Mapping[str,str]、recorded_at、retain_until、target_state、staging_version_id|null、final_version_id|null、record_candidate|null、failure_code|null。source operation/batch及policy由外层精确绑定；record_candidate是2.4全部字段的typed record而非任意dict。metadata caller扩展字段沿原类型明确保存，拒覆盖reserved dayu-sha256/原生身份字段，完整UTF8键值总计<=2048 bytes，不额外含secret。Native操作文件整体预parse cap精确为 `65536 + max_operation_targets*131072` bytes，policy构造检查计算不溢出I64；先有界读+EOF/close，再lexical限制depth<=8、JSON节点<=1024+max_operation_targets*128，再strict parse/exact reencode。body文件不内联进journal。所有target/read attempt计数在解析时用同原policy及当次入口上限核验，不接受body扩容。

每target状态及必需nullable关系：

1. PREPARED：原body文件已经完整fsync/close，L/H和全部意图已durable；无native versions/candidate。
2. PUT_DISPATCHED：先持久此状态，再唯一PUT；其后version响应持久成功才STAGED。
3. STAGED：staging_version_id必需，final/candidate无；重启可HEAD/有界读该原版本，不读latest。COPY前持久COPY_DISPATCHED。
4. COPY_DISPATCHED：有原staging version，无final/candidate；唯一COPY，捕获完整响应后先持久COPIED。
5. COPIED：两version必需；完成精确final有界读取、retention/EOF/close后生成并持久record_candidate，state=READ_VERIFIED。
6. READ_VERIFIED：candidate全字段与intent/policy/versions精确相等；create-once policy+record/dir fsync成功后RECORD_DURABLE。
7. RECORD_DURABLE：完整history reference可用于本batch staging metadata；不再COPY/重算时钟/重新分配ID。

恢复读取任何PUT_DISPATCHED/COPY_DISPATCHED：持久operation HALTED与固定OUTCOME_UNKNOWN，保留整个body/journal/staging metadata/已知远端对象，无自动PUT/COPY/HEAD latest/list/删除。即使本次实际未发出也保守停止；测试明确两个“persist-dispatch后、RPC前”和“RPC成功后、版本持久前”窗口都HALTED。明确拒绝将HALTED重置PREPARED或换operation id重跑同一个原owner请求。NativeJournal corrupt/missing-body/冲突也HALTED或启动失败，不能当absence。

targets_frozen=false时不自动猜测还缺哪些文件、更不做final COPY。若仅PREPARED/STAGED且没有未知RPC，则是尚未提交的失败原batch，可持久ABORTED、保留native证据与原版本、回滚FS staging后允许新独立batch；不是重放/重捕获同一个已存在量化请求。含任何dispatch未知或原FS证据损坏则HALTED、保留现场并停止writer。正常commit只能在所有stage已成功、targets完整冻结后开始，因此恢复frozen=true的target必须至少STAGED，否则corrupt/HALTED。

恢复已冻结STAGED可按原staging精确版本完成COPY；COPIED可用新reservation重读同final version；READ_VERIFIED可exact create/readback同candidate；RECORD_DURABLE可继续metadata commit。恢复不得重新derive当前metadata/config/clock。全部已知版本必须重新确认原保留/读取能力；known version丢失不重发。失败取消只有在无final dispatch、全部已知的未冻结batch才可ABORTED，不能把未知结果取消成已回滚。

## 7. 真正贯通batch、元数据与读取

`_stage_publish/_store_file_s3`的native branch冻结body+intent并执行stage；返回FileObjectMeta仍只有尚未发布的final URI/L/H，native_history=null。**不把staging VersionId写给final URI。** Source/native reader遇本batch未发布target不返回历史成功；若当前pipeline在commit前需要该target，报固定NOT_PUBLISHED，不隐式读latest/staging。必须用现有downloader/cn/sec pipeline测试核实无此依赖；若发现依赖，回plan修原始caller流程，不降级历史保证。

_commit_s3_batch native branch完成所有target到RECORD_DURABLE，随后在staging ticker目录内把每个匹配files[] entry的native_history改为精确reference（final_key→规范handle/filename匹配、L/H一致），并持久metadata。覆盖所有source和processed file写入路径，raw file_entries不能伪造已发行reference；它必须精确命中同owner record且路径/L/H符合，或由本batch发行。任何需要绑定的file缺target/record或有歧义整体失败；无前缀metadata commit。

全部staging metadata ready后沿既有FS swap/backup恢复顺序，metadata_committed之前不得清理原body。source files[]原来是file-entry dict，逐entry新增native_history；**processed meta.files原来是list[str]，保持该inventory，新增顶层file_history:Mapping[str,NativeFileVersionReference|None]，key集合精确等于files集合**，不能把processed strings错当SourceFileEntry。processed新增/移除文件时原子同步该map；Native commit按同一final_key把对应ref填入map。普通源/processed upsert、list_files、get_primary_file、SourceFileEntry.from_dict/to_dict、FileObjectMeta转换、SEC/CN/HK file-entry builders必须保留同一个typed reference；不能有中间转换丢字段。

SourceFileEntry/FileObjectMeta新增 `native_history:NativeFileVersionReference|None`，只扩展文件存储metadata，不扩P04/量化wire。to_dict显式序列化ref的3个canonical字段，不让dataclasses.asdict产生不可JSON化UUID；from_dict对持久文件条目要求native_history键（null合法，缺key是MIGRATION_REQUIRED），拒partial/unknown reference。既有Any边界只保留原签名，不新增/扩散Any；所有新history校验/record/API用闭合类型。creation request可由明确builder填null，不能把缺旧持久字段当兼容读取。

`_FsSourceDocumentMixin.get_source(handle,file_meta)`：native policy启用时要求非null ref，先从固定owner registry查record，验证reference SHA/repository/store、final_key严格属于该handle+filename、file_meta URI/L/H以及recordcontent_type，再建 `NativeHistorySource`。不用current economic/source metadata替代record，不要求current doc目录仍在；因此一个原FileObjectMeta ref在后续覆盖/reset后仍可复读。引用者是否可作量化来源是另一层认证，不能因lookup成功升级权限。

`NativeHistorySource.open`调用同一core-held reader+固定record、host预算后返回caller-owned BytesIO；materialize先完整取得纯bytes再写caller-owned临时文件，并完整控制流清理。量化owner事务只接收所有这些临时资源关闭后的完整纯bytes，不能带Source/stream/path/mmap入锁窗口。普通模式仍建StoreFileSource；native模式missing/null/bad ref不fallback普通get_object。

fresh repository reload必须从metadata+immutable record重建同ref，无进程缓存依赖。读取历史时current final key已成别的版本、加delete marker或doc被reset都不改变原VersionId。SourceSync现有read→locator校验可继续工作，但其EvidenceLocatorV1仍不是native-history/tenant proof，本单元不冒称已改为历史量化receipt。

DocumentBlobRepository保持bytes职责，新增具体窄方法 `read_historical_file_bytes(handle:SourceHandle|ProcessedHandle,name:str,reference:NativeFileVersionReference,*,budget:NativeReadBudget)->bytes`，由同一core验证record和handle/final key后按VersionId读取，不增加Source接口、不接受任意URI/SQL/decoder。现有processed read_file_bytes在native模式从file_history取得ref并消费同一实现；source get_source/NativeHistorySource复用该真实reader路径。历史显式ref读取不依赖current目录仍存在，原调用者须持完整原ref及独立来源准入证明；本API仍不授予tenant/量化权限。若FileObjectMeta带非null ref而运行时未配置native policy，必须报错，不能降成普通current GET。

## 8. Commit、恢复、删除与资源生命周期

FS swap及existing batch journal只负责FS方向，native journal管理版本事实；重启首先按既有FS恢复证据判定staging/backup/target哪个是committed，再核native metadata references与RECORD_DURABLE全集相等，才可进入METADATA_COMMITTED。不能仅见target目录就当commit。若状态不一致/FS swap未知且原证据不完整，HALTED保留，不拿新current metadata修复原版本。

`ensure_batch_recovery`在普通remote_ops和generic orphan/backup清理前先发现所有native operation id；这些id的目录在native恢复结束前必须排除在generic cleanup之外，避免先删除证据。先处理已知native状态与原FS方向journal，再允许既有orphan恢复处理其它id。任何HALTED跨正常/native配置均阻止writer；曾启用native且仍有policy/records/operations而缺当前native配置时，普通模式也不得接管写入/回退读current；固定错误要求恢复正确配置。不能以关闭feature绕过原操作的HALTED。

native状态HALTED或commit前失败时：不得沿旧finally无条件shutil.rmtree(staging_root)删证据；保留native body、target candidate、staging metadata和backup，释放本次ticker文件锁，但宿主发现HALTED后拒绝后续Fins writer操作/新batch，已有reader仅可读已committed refs。不能继续写把同key旧未知请求盖掉。

METADATA_COMMITTED后cleanup可删本地原body和本operation临时metadata；COMPLIANCE staging版本到期前不能删除则登记CLEANUP_PENDING；不要因不可删staging把已committed历史source改成失败。不能删final受保留版本、history record或policy，不触发version删除/expiry/GC。当前本地reset/delete只影响current index/目录；S3 URI delete marker不得消除按version读取，且不能调用DeleteObjectVersion。本版不提供历史GC或自动延长保留；过期后读失败仍不recapture。未解决cleanup状态不删native journal；本版可保留DONE journal，不以删除journal证明历史保留。

所有release/close失败原异常/控制流优先级依v7508，固定notes、不回显VersionId/对象键/凭证/SDK payload；对操作结果是否已持久化与清理结果分别记录。NativeHistoryError继承OSError、固定枚举 `MIGRATION_REQUIRED|NOT_PUBLISHED|CAPACITY|NOT_FOUND|INVALID_RECORD|CONFLICT|RETENTION_UNAVAILABLE|OUTCOME_UNKNOWN|CLEANUP_INCOMPLETE`，不能自动映射量化absence/PENDING/default treatment。库接口不添加通用retry/异常吞掉继续的seam。

## 9. 工作区schema迁移与旧状态

新增 `dayu/cli/workspace_migrations/fins_native_file_history.py`，runner按现有惯例注册，init workspace lock内再取得同一workspace实际WriterLease后幂等执行（活跃Fins writer时fail-fast、零修改）。只对owned source meta.files每entry新增native_history:null；processed files字符串inventory不变，新增file_history映射每个原filename到null；新增格式marker `.dayu/fins_history/format.json`=exact schema `dayu.fins.native-history-format`,version1。已有非null必须完整验证格式，不覆写未知版本/损坏数据。迁移不GET/HEAD/复制用户对象、不为旧数据合成version/ref/历史record，不动原EvidenceLocator/PG行/原source hash。

已有普通remote_ops journal不转成native历史journal，不从其final_verified伪造history。当native模式启动发现未完成普通remote_ops或old FS pending batch，拒绝native writer启动，先使用既有普通模式恢复流程；不会在new native owner里兼容解读旧发布状态。旧源native_history=null在新history模式显式不可准入；只能未来新发布产生新native refs，不能用于悄悄重新捕获某个已存在原量化请求。普通模式仍不声称任何历史保证。全部schema迁移/失败路径有测试。

## 10. 允许文件与分片顺序

精确生产allowlist（已有改动只允许本单元增量，未列文件需回controller重审）：

- 新增：domain/file_history.py；storage/native_history_settings.py、native_history_records.py、native_history_journal.py、native_history_source.py、s3_native_versions.py（均在dayu/fins下）；dayu/cli/workspace_migrations/fins_native_file_history.py。
- 修改：dayu/fins/domain/document_models.py；dayu/fins/storage/s3_file_store.py、_fs_storage_infra.py、_fs_storage_core.py、_fs_repository_factory.py、_fs_source_document_core.py、_fs_processed_core.py、_fs_blob_core.py、_fs_storage_utils.py、writer_lease.py、repository_protocols.py、fs_document_blob_repository.py；dayu/fins/pipelines/sec_download_persistence.py、sec_download_source_upsert.py、cn_download_source_upsert.py；dayu/services/startup_preparation.py；dayu/cli/workspace_migrations/runner.py。
- 文档：dayu/fins/README.md、tests/README.md；仅若startup env示例属于配置职责则dayu/config/README.md对应当前真实行为。根README只加必需启用/迁移操作，无未来功能宣传。
- 测试新增：tests/fins/test_native_file_history_models.py、test_native_file_history_records.py、test_native_file_history_s3.py、test_native_file_history_batch.py、test_native_file_history_source.py、test_native_file_history_lifecycle.py；tests/cli/workspace_migrations/test_fins_native_file_history.py。
- 已有测试修改：tests/fins/test_s3_file_store.py、test_store_source.py，tests/integration/investment/test_fins_s3_blob_repository_minio.py，tests/cli/workspace_migrations/test_runner.py；相关现有source/processed metadata fixture若因新持久字段失败必须先列精确路径/hash并回plan补allowlist，不能随意改全test tree。
- plan/review/implementation/fix/control artifact写docs/reviews，与用户preexisting unknownroot报告隔离。

### S1 Model、policy、record owner、迁移

实现第2/3/9节及strict config parser；验证create-once竞争/崩溃/精确冲突/原数据不变、ref序列化、迁移缺字段不造版本。新record模块可作为后续slice依赖，**不能单独宣布history功能完成**。未写S3/host/quant。

### S2 S3真实version/retention/budget能力

实现第4/5节native客户端及协议，原客户端不改语义。测真实boto向loopback故障HTTP server只发一次请求、固定VersionId/CopySourceVersionId参数/响应、COMPLIANCE与EOF/关闭取消、超cap前零GET/spool。只增加有消费计划的能力，不把helper返值当接入完成。

### S3 Native batch/journal与metadata commit

实现第6/7/8节核心发布链、异常保留和fresh reload metadata refs；要看到真实caller消费目标VersionId，持久record后写元数据，不只pass-through。所有crash window有故障注入，未知RPC不重发/不HEAD。累计budget覆盖完整batch。

### S4 Repository/Source/pipeline/startup贯通

所有file-entry转换保留ref，get_source和materialize通过历史record精确GET；host policy/客户端/lease/recovery顺序和清理完整。验证SourceSync当前完整链仍工作，同时不升级其tenant/locator authority。无tenant-from-ticker；本单元不改connector认证语义。任何调用点需要新material contract时停止当前slice回plan，不能造Optional绕过。

### S5 Native integration、aggregate review与交付

在隔离MinIO临时bucket启用versioning+ObjectLock，完整publication→metadata→fresh reload→key overwrite→原ref GET、delete marker/reset后原ref复读、锁定版本删除拒绝、未知ACK与create-once恢复。只对fixture新对象设置COMPLIANCE，不对用户bucket执行写入/锁定/策略变更。真实依赖测试和aggregate deepreview完成前整个work unit不accepted；即便物理history通过，量化十shape/issuer/tenant/owner/88表及完整业务验收仍分别OPEN，原goal保持active。

## 11. 验收与真实命令

每slice需implementation artifact、受影响tests、pyright与whole-module coverage>=80%，独立代码review及finding修复/re-review；新模块没有排除新增失败分支来抬coverage。用source目录+具体include测量，避免cov预导入模块改变import顺序；保留collection/config错误与执行结果区别。

先`source .venv/bin/activate`。S1–S4 unit命令以新5个tests/fins模块和migration模块，加原S3/StoreSource受影响测试为核心；`pytest ... --noconftest -q -o addopts='' -p no:cacheprovider`仅用于不依赖conftest的纯单元。需要conftest的现有lane必须正常收集，不能用noconftest伪造通过。pyright覆盖所有修改production/test文件，原有范围内错误同步修复但不扩无关scope。

Native lane：`pytest tests/integration/investment/test_fins_s3_blob_repository_minio.py -q -m integration --timeout=120`，真实隔离Docker fixture；部署前须同原Fins S3 lane与startup cleanup/metadata migration回归。当前Docker CLI存在但daemon连接失败，postgres executable缺失；这只是环境观测，不能计为tests passed。待代码review通过后处理本地测试服务就绪再跑，不冒称有native证据。

关键oracle：

1. 返回staging版本vS、final版本vF不同，最终metadata/record/GET均用vF，COPY请求用vS。
2. 原ref重复读在current key覆盖、delete marker、reset目录后仍给相同完整旧bytes。
3. 缺/错/null version、sha/size冲突、retention不足、EOF/close/取消失败零历史source发布，完整资源关闭。
4. link/fsync前后崩溃保持first binding不可覆写，fresh reload不依赖内存cache。
5. PUT/COPY dispatch模糊后HALTED，保留证据、零重发/零HEAD latest/零metadata success；known-version恢复只用原token与原时间。
6. 全batch预算超限没有部分metadata commit，失败不退native reservation；header/body双重长度和独立SHA。
7. 普通metadata转换、SEC/CN/HK、fresh runtime、所有新旧mode迁移语义一致；不产生兼容source admission fallback。
8. Config/body不能选择历史authority、repo/store冲突拒绝；SourceSync tenant仍不被猜测或伪造。

## 12. Checkpoints与stop conditions

plan双审H/M/L=0/0/0后，仅把本新plan/review artifact加入本地accepted-plan commit，不stage已有50/44改动。代码slice accepted commit只可包含本单元增量；遇无法从preexisting基线安全分离的index/hunk/依赖时，先在可审查隔离snapshot/worktree重定基线，不能把他人改动顺带提交。commit前重新冻结exact HEAD/source pins；不push/PR/merge。

开放且阻塞本单元acceptance：plan自身material finding；实际caller/fixture导致遗漏文件或模式；create-once/retention/故障oracle失败；SDK真实retry或资源清理不符合；native daemon尚不可用；whole-module覆盖/type gates未过。均由Root裁决并持续修复；无需用户重复授权普通工作。

独立后续单元（不阻塞正确物理backend编码，阻塞量化activate/原goal完成）：真实authenticated Principal/tenant route、历史producer/profile/key/revocation、量化K→native ref原始mapping、完整十shape/constructor/consumer/oracle、O02/O26/O49实际SQL/权限/lock footprint及native PG、提案→模拟成交/账本→收益风险成本→人工决策全链。不能把这些状态改成true。

## 13. 冻结来源与读回

以下source pins界定本候选事实，不把private文档或静态hash当runtime验证；任何漂移先停止当前gate并重新冻结。

| 绝对路径 | SHA256 |
| --- | --- |
| `/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/root-business-retained-resource-budget-version-finite-adoption-v7510-20261021.json` | `ebb7876f98f95b977fb64f17da577e8e42f72d04764ecd4cbbc3284cd2c93fa9` |
| `/Users/wsk/Documents/ChatGPT/投资agent/docs/reviews/root-business-O26-O49-C2-C7-source-admission-boundary-finite-adoption-v7506-20261021.json` | `6dbc1a8071e13046e132223cb9cf9e5eef2f84311e12a4919a8bbce5144c459f` |
| `/Users/wsk/workspace/dayu-agent/AGENTS.md` | `a23286913c328e1041659a8bc58c49345a23cec89ab78127123228a532f9296e` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/s3_file_store.py` | `2e137be5ac4efe943eb49355e2ad8d28b38143ef56ff3d172289e374088d8b58` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/remote_op_journal.py` | `dd70f89911820e6f4f21a612f6373c6230e5e333c4747ba558d2ff96b03359a6` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_storage_infra.py` | `14aa7fc6779486e4f83318ae011bb2eed940bd7538108e00a32e51c4ef0ad544` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_blob_core.py` | `b68f62959382ec296a31776574eeefdeb5107190f8411dc2f00c3932bbfa7045` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_source_document_core.py` | `a10239bbcbf11de0efe3ed8241656d4d49c1252150e7fda8740855f3b45c55e4` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_storage_utils.py` | `3393ef1272e46bcf6ba7c08f3bb991fe83922b2717943291e03374bd8a8e7f97` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/store_source.py` | `f9db5772ffd9d98416b49e8ca14a4f195aacd6ed48bbea12f1e4e22f9e060a55` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/domain/document_models.py` | `07b85647765e768f4ba525aa4c8f0fd83f77eabdb8c40495ea5127bd66389fa0` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/source_sync_runtime.py` | `0b5597795fda8bc38e9e17da390e8c640381d7523ca4eefb21ab762cd446cd8f` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/domain/evidence_locator.py` | `c801cc957117f6bd98857c044830e9338050fffafa746503b1af4be3e441e237` |
| `/Users/wsk/workspace/dayu-agent/dayu/investment/config.py` | `93e475ec4d259f540e397c4df203ee6298831ce861c5b2b635001e8c81c2ec1a` |
| `/Users/wsk/workspace/dayu-agent/dayu/investment/composition.py` | `78d4c818255b2a5b7bee950256b6c5f888192cbbcdb97e14f21f40b1dddb2ced` |
| `/Users/wsk/workspace/dayu-agent/dayu/investment/domain/producer_receipt.py` | `0af2a6c69238a315dcfdb20bc9d217f5ea35e7fe5fa719aa999da0e225d27b38` |
| `/Users/wsk/workspace/dayu-agent/dayu/services/startup_preparation.py` | `77aa56057ce4c07c9cfb1fe7fdc8790e019527cf1d892ea81fd49c49900ec92a` |
| `/Users/wsk/workspace/dayu-agent/dayu/startup/platform.py` | `56fe2c39e3f135050a293ae4c4ba257a19863cf2f73be29083eeb0053d85c2bc` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_repository_factory.py` | `1735d92e9bd3305dc21e81d2a5283abe6628c3af1fc99d203180d3abba00347b` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/fs_source_document_repository.py` | `6d0a270adc43878377a2238256fdf28aa57b6cf01d75c12f3de83c2d3e4dd411` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/fs_document_blob_repository.py` | `cc344240b5c22d956aded67eecf86d77fa6ddf14243e3533b7393839c95fd662` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/repository_protocols.py` | `a0385b37033438bdf6521d31b096b55c70142cc21438a82df1e349a49b7c4be0` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/writer_lease.py` | `0ef64df17a46c3e11931c88e3ba2df0aa5d0ca4914bd279c0c4385c956c4a830` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/service_runtime.py` | `e34e4a59ca4b247b00c7a50b18fe3249fd98a6b5e5d55053376a847582e403f8` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_download_persistence.py` | `d4a731cb85ef5b7b923fcf60f65a00ea97a56d33e1ee9c45812d9adc3c19dae9` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_download_source_upsert.py` | `058b07d21c72db4161252fcb30f927c72a16d7fb2e2f1586323897dd928a4417` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/cn_download_source_upsert.py` | `fc0ccad30883c7b9346aac453415ae0215a555cc9e04b29cb2733d3f96e2574e` |
| `/Users/wsk/workspace/dayu-agent/dayu/cli/workspace_migrations/runner.py` | `f171638ad9217c07d4d834328e1ac7957f331c3be5ae9368c011a67cbf6663a7` |
| `/Users/wsk/workspace/dayu-agent/dayu/investment/connectors/source.py` | `7253ddd9678e17f6669296922482006539f9d7cd1b7682a97d21755e212239b6` |
| `/Users/wsk/workspace/dayu-agent/dayu/investment/domain/source_payload.py` | `082549d61f9e3005bda9fa42e5097eaf9a948265c0dd8f00e07d7fb9cee97a9d` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_s3_file_store.py` | `1e07ab26227c859027ff88169d1b69eeee3e93dc7a86c828ca529a104a187227` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_store_source.py` | `9aa8904cb7e0e9ec344232ff21d3b5a0eb1591c83fc1478f0ce7601f8f545c18` |
| `/Users/wsk/workspace/dayu-agent/tests/integration/investment/test_fins_s3_blob_repository_minio.py` | `4ee94a5558177dbb4a7e46f5f3c00e12ee96d64b9add347fabb465a26277ea3e` |
| `/Users/wsk/workspace/dayu-agent/tests/README.md` | `050e684838f96b066002ac94f03dc8af0016eef5f7970d6594045219a2dbea6a` |
| `/Users/wsk/workspace/dayu-agent/pytest.ini` | `6fa5251175419d74e2f3c5d55839d9dc72837036808c2ae84386ad6890858fdf` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_processed_core.py` | `9f418e0fd1bf0b860d067affbd18820a9f0c0bb8d24a55f4eefbf23561cd5c65` |
