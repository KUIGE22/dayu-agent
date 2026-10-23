# Fins 原生文件历史版本：完整实施计划 v3

## 0. Gate、目标与原业务范围

- Work unit：FINS_NATIVE_FILE_HISTORY。Gate=plan candidate，尚未通过review/accepted-plan-commit；不允许implementation agent自行提前编码。
- Controller/plan author=Root；独立review A/B；通过后由快速模型实现，Root复现/裁决与最终验证。使用Gateflow；用户已明确Root规划/审核、普通编码用快速模型并持续授权，不再请求同一授权。
- 本单元的实际交付是一个贯通真实Fins调用链的能力：**原生COPY结果 → 一次发行的持久文件版本记录 → 元数据引用 → fresh repository reload → 按原VersionId完整有界读取**，并包含故障/恢复/迁移/生命周期。
- 这是原“不可变数据→研究→提案→模拟账本→收益风险成本→人工决策”必需的数据层实现，原目标、十shape完整递归、88表/full-N/64/三臂不缩减。本单元不把文件版本记录当量化ResourceObject的tenant mapping、producer/profile/trust/receipt或O02权限；这些量化准入仍是后续完整source/SQL/锁单元的阻塞门槛。
- 本单元可以独立证明物理文件历史复读，不能声称quant source accepted或business loop accepted。既有普通Fins模式不具有新历史保证；quant路线不得fallback到它。
- 基线：repo=/Users/wsk/workspace/dayu-agent，branch=codex/fact-promotion-auth，HEAD=27a1d13bdd680b9a050db5f2dff0cc0e2ec5d5dd；已有50 tracked unstaged/44 untracked，index当前无staged。必须保护原有改动及unknown root_supervisor材料。源码pins见末节；允许修改只限本计划列出的本单元增量。

前版v1冻结SHA `74932f27585d492d645e8ae0b518fd34e2ce803d5c7b738aaf52bbeaabe04e0a`，首审FAIL；v2冻结SHA `2bf926cf78cdfe44463bf2ffd22b418b39acbcc914345c2b1750c2c92d2add37`复审确认原8项已修复，但新增恢复/读取/inventory问题且S1准备发现错误ABI/policy schema缺口；本v3是这些修复候选，尚未重审。独立审查原件保留，不以本候选覆盖前版。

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

NativeReadLimits字段精确为 `max_object_bytes:int`、`max_native_read_reservation_bytes:int`、`max_backend_attempts:int`、`max_read_chunk_bytes:int`；均exact int、1..2^63-1、无默认。它们只实现v7510物理读取部分，**不能替代量化七字段全操作逻辑预算**。NativeReadBudget持不可变limits及已保留bytes/attempts；`reserve(byte_length)->NativeReadReservation`原子检查L<=object cap、L+1无溢出、attempts+1和累计L+1不超限后增加，永不退款。返回本budget实际发行的一次性NativeReadReservation（ordinal:int,reserved_bytes:int,byte_length:int，frozen/slots）；内部以对象identity登记，`start(reservation)`仅接受本budget尚未start的同一对象，标记消耗一次GET；`observe(reservation,n)`按实际body返回bytes累计，拒负数/非exact int及超过该reservation L+1，线程锁保护。不能new一个字段相同的reservation冒用，不refund、不跨budget/attempt复用；这些仅物理budget所有权，不是tenant authority。

batch读取的每次reserve结果必须先追加到native journal再GET，不能仅保存在内存。SDK reader明确接收同一budget及该reservation，调用start/observe但绝不第二次reserve；普通已发行消费先内存reserve再调用同一SDK实现。恢复用旧列表重建已消费总量，任何新GET必须新reserve/ordinal，不能把旧RESERVED token拿来再GET。操作journal的 `read_attempts` 为连续ordinal列表，entry精确含 `ordinal:int,read_id:UUID,target_id:UUID|null,file_reference:NativeFileVersionReference|null,reserved_bytes:int,outcome:RESERVED|COMPLETE|FAILED,actual_received_bytes:int|null`；本次publication读target_id非null且file_reference=null；保留旧ref的候选计算读取target_id=null、file_reference必需且在before metadata冻结，二者恰选一；reserved_bytes固定为原L+1。COMPLETE/FAILED在本次实际资源关闭后保存实际返回数，进程中断的RESERVED保留actual=null，不能当零或声称精确实际下载量。恢复从完整列表重建累计reservation/attempt，不退款；对在途旧readonly GET只能在原owner已真实退出或同一writer guard/fence证明已释放后，以新reservation重读同一已知版本，且受原总cap约束。已知hash/身份/关闭/取消/容量错误HALTED，不自动重读；readonly进程崩溃时的未知观测不证明旧attempt成功。

普通Fins Source.open每次构建一个由host policy得来的本次读取budget；publisher在整个batch共用一个budget；未来量化graph adapter必须把同一个物理budget作为其全操作七字段预算的组成部分传入，不得逐page/64/source重置。此版不实现缓存或十shape graph verifier，也不宣称上述普通open是量化完整budget。

### 2.3 NativeHistoryPolicy

frozen/slots字段：`repository_id:UUID`、`store_id:UUID`、`policy_id:UUID`、`endpoint_url:str`、`region:str`、`bucket:str`、`retention_seconds:int`、`connect_timeout_seconds:float`、`read_timeout_seconds:float`、`max_operation_targets:int`、`max_metadata_files:int`、`max_metadata_bytes:int`、`read_limits:NativeReadLimits`。复用现有S3 settings的endpoint/region/bucket验证语义；identity三UUID非nil；数字拒bool、有限正数、retention加法不得超过datetime域；max_operation_targets限制publish+delete总数且不超过max_backend_attempts；max_metadata_files/max_metadata_bytes是整个ticker metadata树冻结的必填正I64上限，既有限制和新metadata cap均不能裁剪输入。policy不含凭证值/环境变量值；原S3 credentials custody不变。凭证可以轮换，endpoint/region/bucket/store绑定不能在同policy_id下改变。policy canonical bytes/hash必须持久保留供历史记录验证。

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

existing batch token id精确为现有生成器uuid4().hex的32位lowercase hex；staging_key精确为 `.dayu-staging/native/<operation_id>/<target_uuid>/<raw_sha256>`。final_key只允许原owner的4段 `ticker/(filings|materials|processed)/document_id/filename`，或rejected filing的5段 `ticker/filings/.rejections/document_id/filename`；二者由明确NativeFileLocationKind枚举 SOURCE|PROCESSED|REJECTED区分，不通过caller任意前缀猜测。ticker和document_id/name均验证原normalizer输出等于输入；拒空、dot、slash/backslash等非法段。完整UTF8<=1024 bytes；不接受其它布局。

canonical编码：sort_keys=True，ensure_ascii=False，separators=(',',':')，allow_nan=False，无尾换行。decoder先检查<=65536 bytes、只允许一个顶层object且值只能是此表primitive（policy另有exact read_limits object），拒duplicate/missing/unknown keys/NaN/Infinity/bool-as-int/浮点整数/非法UTF8/trailing/reencode不等。使用Fins已有JsonValue类型与明确typed校验，不能把json.loads的任意树当domain evidence。

`record_sha256 = SHA256(b"dayu.fins.native-file-version.record.v1\0" + canonical_record_bytes)`；policy hash使用独立域 `b"dayu.fins.native-file-version.policy.v1\0"`。两者不等于raw content SHA、receipt SHA或量化root，不改原hash preimage。recorded_at/retain_until/file_version_id在首次intent确定，重放不重算；recorded_at取UTC microsecond，retain_until把recorded_at+retention_seconds向上取整至UTC整秒再编码六位microseconds=000000，避免SDK/后端timestamp精度截断造成保护比记录短。原量化ResourceObject五字段K没有在此记录里被重新分配或简化。

### 2.5 固定错误ABI与policy编码

`NativeHistoryErrorCode(str,Enum)`值精确采用第8节枚举。`NativeHistoryError.__init__(code:NativeHistoryErrorCode)`只接受该enum，无caller message/payload；继承OSError，readonly `code:NativeHistoryErrorCode` property；OSError消息固定为 `native_history:<code.value>`。`NativeHistoryConflict.__init__()`无参数，固定CONFLICT。值模型/codec不合法用INVALID_RECORD，cap用CAPACITY，missing record用NOT_FOUND，未迁移用MIGRATION_REQUIRED；原始取消/控制流保持原对象。settings错误统一现有S3SettingsError固定字符串 `native history settings invalid`，不插入env值/原JSON/SDK秘密。不能另造message ABI。

policy canonical JSON exact必需keys为 `schema,version,repository_id,store_id,policy_id,endpoint_url,region,bucket,retention_seconds,connect_timeout_seconds,read_timeout_seconds,max_operation_targets,max_metadata_files,max_metadata_bytes,read_limits`；schema固定 `dayu.fins.native-history-policy`，version exact int1。read_limits exact为2.2四字段；UUID使用2.4 canonical字符串；timeouts为finite正float且不能bool，int输入在typed builder转换成float后编码，decode持久policy要求原canonical浮点表示。其它数字exactint。编码与2.4相同ensure_ascii=False/sort/separators/noNaN/no换行，<=65536bytes，拒duplicate/missing/unknown/非法UTF8/trailing/重编码不等；domain primitive转换只复用已有JsonValue类型，不复用ensure_ascii=True的旧encoder。

纯API精确为 `encode_native_policy(policy:NativeHistoryPolicy)->bytes`、`decode_native_policy(raw:bytes)->NativeHistoryPolicy`、`native_policy_sha256(policy:NativeHistoryPolicy)->str`，record对应 `encode_native_record(record:NativeFileVersionRecordV1)->bytes`、`decode_native_record(raw:bytes)->NativeFileVersionRecordV1`、`native_record_sha256(record:NativeFileVersionRecordV1)->str`。fixed schema/version/retention_mode由codec写入并在decode严格核，不需caller传可变schema串。

settings env JSON exact keys是policy持久keys去掉 `schema,version,endpoint_url,region,bucket`，read_limits same exact四字段。缺失/空表示None；非空先按65536bytes cap、strict single object/duplicate/nonfinite/unknown/missing检查；env非canonical空白合法，持久编码仍canonical。SDK credentials不属于任何JSON。既有typed S3StorageSettings只复制endpoint/region/bucket，不能读access_key_env/secret_key_env对应值；settings parser不触发RPC/FS。

### 2.6 原生RPC返回类型

`StagedNativeObject`为frozen/slots，字段精确 `staging_key:str,version_id:str,raw_sha256:str,byte_length:int`；`CopiedNativeObject`字段精确 `final_key:str,version_id:str,copy_source_version_id:str`。key/L/H来自精确原request，version字段来自该实际SDK成功响应，完整校验后返回；它们是未升级为来源authority的物理结果，真实caller必须消费到journal/record/metadata。`NativeHistoryConflict`是NativeHistoryError(CONFLICT)的具体子类；所有其余错误按第8节枚举，不需实现者另发明错误ABI。

## 3. 真实持久owner、位置与create-once

owner=FsStorageCore同一workspace仓储集合，不能经DocumentMeta arbitrary dict或外部caller factory写history。固定root：

`<workspace>/.dayu/fins_history/v1/<repository_uuid>/`

- `policies/<policy_uuid>.json`：create-once canonical policy；
- `records/<file_version_uuid>.json`：create-once canonical record；
- `operations/<batch_token_id>.json`：只供该native模式的可变恢复journal；
- `operations/<batch_token_id>/<target_uuid>.body`：在首次PUT前已完整有界读取、SHA/长度核定、fsync+成功关闭的原始候选bytes。

所有路径只由固定root+严格UUID/token生成，不接body URL/path；目录0700、文件0600，拒symlink与非当前进程UID owner的已有history路径，拒repository/store/policy身份冲突。workspace管理员/运行进程为信任边界；本地文件hash不构成外部来源签名。source reset/delete、ticker备份/目录swap不覆盖该root。

新增 `native_history_records.py`：具体storage owner `NativeHistoryRecordStore(workspace_root:Path,policy:NativeHistoryPolicy,*,create_directories:bool)`，由同core strong持有。构造只绑定固定root；create_directories=False零mkdir且所有publish拒绝，读取允许；True安全建立必要路径。私有codec I/O不暴露任意路径。方法精确 `publish_policy_once(policy:NativeHistoryPolicy)->str`返回policy hash（完整policy必须等于owner冻结policy）；`publish_record_once(record:NativeFileVersionRecordV1)->NativeFileVersionReference`（repo/store/policy_id/hash与owner一致）；`read_policy(policy_id:UUID)->NativeHistoryPolicy`（同repo/store历史policy可不同policy_id，验证其canonical及内容ID）；`read_record(reference:NativeFileVersionReference)->NativeFileVersionRecordV1`（先ref repo/SHA，再record/fileUUID+policy文件hash/repo/store绑定）。read历史policy允许轮换后的旧policy，native client仍必须同store/endpoint/region/bucket；当前host caps与原操作/历史policy caps取更紧不扩大原budget。owner不接受独立env/credentials或arbitraryrecordpath。create-once实现同目录temp写完整canonical bytes→flush/fsync→成功close→原子hard-link到final（存在则有界完整读取并逐byte相等才idempotent）→parent dir fsync+close→移除temp并再次dir fsync。任何步骤失败不返回成功；link后不确定时保留final/temp及journal candidate供精确重查，不能覆盖final。读用O_NOFOLLOW、stat regular file/UID、最多65536+1 bytes完整EOF+close；本环境要求支持hardlink/目录fsync的本地POSIX文件系统，不支持则在启动准入阶段报错，不退回replace。

record与policy first-write胜出，冲突稳定NativeHistoryConflict；同UUID但任何字段不同不覆写、不删除旧记录、不选择latest。全部record bytes候选先在journal中持久保留，所以create/fsync模糊可在重启后用原bytes做exact readback与dir fsync；不得重新选VersionId。新记录可在FS metadata commit前存在，但尚未出现在committed files[]时不表示source/O02已发布。

## 4. 部署装配与客户端生命周期

新增 `native_history_settings.py` 的 `load_native_history_policy(env:Mapping[str,str], s3:S3StorageSettings)->NativeHistoryPolicy|None`。固定环境变量名 `DAYU_FINS_NATIVE_HISTORY`；缺失/空表示普通Fins模式，非空必须strict JSON、精确identity/retention/timeouts/targetcap/metadata文件数及总bytes cap/read_limits字段，endpoint/region/bucket从同一已验证S3 settings复制，不由body重复提供。无生产数字默认，不向PlatformSettings新增quant profile字段。

启用native history必须已有S3 store；非S3或disabled/development平台配了此值即启动配置错误，不静默忽略。直接repository/native integration fixtures可显式注入policy以测试，不是production authority。此环境变量是物理Fins部署配置，不能当可信tenant/历史producer/caps registry或P04认证。

在 `_build_s3_store_from_settings` 中：strict settings/policy解析先于workspace/PG/Host副作用；构造store→coordinator.s3先接管→`store.configure_native_history(policy, *, access_key=credentials.access_key, secret_key=credentials.secret_key)`→head/versioning/ObjectLock准入→writer lease→同一repository_set/core。configure创建独立native boto client，`Config(retries={"total_max_attempts":1,"mode":"standard"}, connect_timeout=...,read_timeout=...)`；既有普通client重试行为不变。native所有PUT/COPY/GET/HEAD只走此client，不支持ambient credentials/session/caller client。configure的access_key/secret_key是startup原本已读取的同一typed credentials的显式仅调用参数，构造native client后不存入store/policy/journal/dataclass/repr；不重新读env、不输出值。正常client已由coordinator接管后再出生native client；native client一出生立即存同store owner，随后执行只读准入；出生后任何异常由该owner释放。

`build_fs_repository_set`明确新增 `native_history_policy:NativeHistoryPolicy|None`、`native_writer_lease:WriterLease|None` 参数；与已有repository_set复用互斥检查相同：复用set时不得再传store/policy/lease。写模式native policy存在必须持同一actual WriterLease；read-only create_directories=False不要求writer lease，但不允许mutation。Host把已取得的同一lease传入core，不能造另一个PID/布尔token替代。

WriterLease新增 `native_operation()` contextmanager：用已有_release_lock包住一次实际native mutation/dispatch→结果持久化/commit；进入前检查未开始release、未unlock/stream-close-complete/indeterminate且原锁流live，退出必归还。实际现有方法是release()，不虚构close别名；release从其它线程等待guard结束，同线程在guard内部release必须拒绝，不能借RLock重入提前unlock。新增release-started与guard-depth仅用于该实际lease生命周期，非tenant/auth capability。每次stage及整个commit持guard；guard失效后禁止任何结果回调再写journal或FS。保留现有lease安全失败/重试状态，不重写为新supervisor框架。

准入只读GetBucketVersioning==Enabled、GetObjectLockConfiguration==Enabled，并验证endpoint/region/bucket与policy绑定；不自动开启versioning/ObjectLock，不延长生产bucket默认策略。实际COMPLIANCE到期回读在每个版本发行时验证。S3-compatible服务只有通过本单元实际native lane才可声称其测试能力，不能把SDK stub支持当部署证明。

此native backend只做现有单PUT/单COPY支持范围，configure在任何RPC前要求policy.max_object_bytes不超过现有单对象5GiB常量；不偷偷切multipart或分片。超范围容量失败，不裁剪源集合；原量化wire的I64域及全布局要求不因此收窄为该backend常量。

`S3FileStore.close()`必须释放同一实例普通/native两个实际client；第二client出生失败时coordinator仍持store。所有close路径保留原控制流异常、同时尝试未完成的client清理、固定safe notes，不能一个close抛错就漏另一个、不能把失败释放状态推断成功。PreparedHostRuntimeDependencies和StartupCleanupCoordinator既有owner与关停顺序不重写。

## 5. Native S3明确API与I/O

保留普通FileStore/StagedFileStoreProtocol的现有六方法/当前模式；新增窄 `NativeVersionedFileStoreProtocol`（与普通协议独立、无通用execute）。S3FileStore实现并由Fs core仅在policy存在时使用；结构类型检查本身不授予history准入，policy必须精确匹配已配置native client。

新增typed方法：

- `put_native_staging(intent:NativePublishIntent, body_path:Path)->StagedNativeObject`：调用一次PUT，指定预定staging key、COMPLIANCE及retain_until，`ChecksumAlgorithm="SHA256"`和原SHA的base64 checksum；caller stream为已经冻结、可重读的本地原body，精确调用形态调整为 `put_native_staging(intent:NativePublishIntent, body_path:Path)->StagedNativeObject`，此Path只由core从operations固定root构造、不是public API用户路径。方法先O_NOFOLLOW打开原body，有界核L/H/EOF并成功关闭验证流，再重开同一已冻结regular file为SDK body（比较原fd stat的dev/ino/size、同UID、拒链接替换）；该第二owned流在唯一PUT结束后无论成功失败均finally关闭，关闭成功且完整SDK响应校验后才返回版本。SDK不可获得已关闭的验证流。返回仅该实际staging VersionId；缺失/null/错响应均失败。
- `copy_native_final(intent:NativePublishIntent, staged:StagedNativeObject)->CopiedNativeObject`：COPY明确CopySource Bucket/Key/**VersionId=staged.version_id**、原final key、原content_type和metadata（保留dayu-sha256），显式COMPLIANCE/retain_until；只一次RPC。完整SDK响应、HTTP200、目标VersionId、CopySourceVersionId与原staged相等均必需；200嵌入错误由SDK异常处理，不用状态码替代完整响应。[AWS CopyObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html)
- 私有 `read_publication_candidate(expected:NativeVersionReadSpec, *, budget:NativeReadBudget, reservation:NativeReadReservation)->bytes`：只由持actual writer guard的core在COPIED阶段调用；NativeVersionReadSpec为frozen/slots精确字段 `final_key:str,final_version_id:str,raw_sha256:str,byte_length:int,retain_until:datetime`，从同一durable COPIED intent和该operation冻结policy构建并逐字段比对，两native版本/target/policy绑定完整。publisher先按2.2对同budget reserve并持久该reservation，再调用SDK reader.start一次，reader不重复reserve；此API不要求registry record、不生成reference、不向repository普通消费者暴露。它只提供以下严格bytes验证。
- 消费入口是core的 `read_historical_file_bytes`；必须先按ref查完整record/policy、核上下文，再由同一私有reader消费NativeVersionReadSpec及由本budget先发行的reservation。SDK层不承担registry lookup。两个入口均采用同一有界读取实现，不能共享一个会绕过owner lookup的public record-less入口：按2.2只reserve一次，验证spec.L==reservation.byte_length，start在GET/分配spool前；GET精确VersionId，无Range/PartNumber/解压转码；Body一取得立即finally保护。读body前核HTTP200、响应VersionId、exact ContentLength=L、无ContentRange/DeleteMarker、ObjectLockMode=COMPLIANCE且实际retention>=record.retain_until（延长允许，缩短拒绝）。按n=min(chunk,remaining L)短读推进、恰L后单次read(1)==EOF；实际bytes计量，SHA对独立record.rawSHA，所有Body/spool/临时资源close后返回不可变bytes。L=0在物理层可按EOF验证，不推导任何TREE/PAGED/SINGLE语义许可。所有原v7510成功/异常优先级不退化。

版本令牌不从ETag/HEAD latest/staging path猜测；已发行消费路径的record lookup先于实际读取；首次发行候选读回明确不查尚不存在的record，而要求actual guard和原durable COPIED intent。过期/不可读/权限/retention不符均失败，不重COPY、不用current key。新scope仅物理字节；完整原producer/tenant/profile/十shape证明仍在后续owner验证，返回bytes不具该authority。

## 6. Intent、操作journal与具体状态机

native journal为新精确schema `dayu.fins.native-history-operation,version=1`，只写operations命名空间。普通remote_ops journal格式与当前模式语义保持独立；同batch只由一个模式owner管理，不同时写两种remote journal（已有FS方向journal仍保留）。stage调用按现有pipeline逐项新增intent；**完整targets集合在commit开始、第一次final COPY之前冻结**，按final_key排序，上限host policy；不是在尚不知道全部文件时伪称已经全量冻结。冻后不得新增/删除target；prepared冻结也冻结本批全部原业务metadata，公开mutation/新增stage/delete/upsert均拒绝再改本batch，只有owner内部确定性ref patch允许。不能把RLock重入当business mutation许可。不因额度缩成前缀。

operation字段：schema/version、operation_id、ticker、repository_id/store_id、policy_id/policy_sha、created_at、state、targets_frozen:bool、targets（完整有序NativePublishIntent列表）、delete_targets（NativeDeleteIntent，精确 `final_key:str,prior_reference:NativeFileVersionReference|null`；metadata删除之前的原ref冻结在此，旧非历史文件可null）、read_attempts（2.2的完整reservation列表）、before_target_exists:bool、before_manifest:tuple（begin冻结）、prepared_manifest:tuple|null、after_manifest:tuple|null（6.1定义）、assignments（6.1定义），无caller自定schema。state闭合 `OPEN|ABORTED|METADATA_COMMITTED|CLEANUP_PENDING|DONE|HALTED`。

NativePublishIntent精确字段：target_id UUID（首次分配）、file_version_id UUID（首次分配）、final_key、staging_key、raw_sha256、byte_length、content_type、metadata:Mapping[str,str]、recorded_at、retain_until、target_state、staging_version_id|null、final_version_id|null、record_candidate|null、failure_code|null。source operation/batch及policy由外层精确绑定；record_candidate是2.4全部字段的typed record而非任意dict。metadata caller扩展字段沿原类型明确保存，拒覆盖reserved dayu-sha256/原生身份字段，完整UTF8键值总计<=2048 bytes，不额外含secret。Native操作文件整体预parse cap精确为 `65536 + max_operation_targets*262144 + max_backend_attempts*1024 + max_metadata_files*32768` bytes，policy构造检查每次乘加不溢出I64；先有界读+EOF/close，再lexical限制depth<=10、JSON节点<=4096+max_operation_targets*8192+max_backend_attempts*32+max_metadata_files*128，再strict parse/exact reencode。body文件不内联进journal。metadata还要求<=256 key/value pairs（UTF8总计仍<=2048），避免单靠字节cap放任节点数。所有target/read attempt/manifest计数在解析时用同原policy及当次入口上限核验，不接受body扩容。writer每次更新前先用同一canonical encoder/reader上限校验完整新journal，再原子durable更新；不能产生下一次无法解析的合法状态。所有policy算术和完整journal max cap若超I64均在首次RPC/写操作前拒绝。max_backend_attempts表示最多attempt记录数，与targets独立计入容量。

每target状态及必需nullable关系：

1. PREPARED：原body文件已经完整fsync/close，L/H和全部意图已durable；无native versions/candidate。
2. PUT_DISPATCHED：先持久此状态，再唯一PUT；其后version响应持久成功才STAGED。
3. STAGED：staging_version_id必需，final/candidate无；重启可HEAD/有界读该原版本，不读latest。COPY前持久COPY_DISPATCHED。
4. COPY_DISPATCHED：有原staging version，无final/candidate；唯一COPY，捕获完整响应后先持久COPIED。
5. COPIED：两version必需；core在writer guard内从本COPIED intent构建唯一NativeVersionReadSpec，通过read_publication_candidate完成精确final有界读取、retention/EOF/close后生成并持久record_candidate，state=READ_VERIFIED。
6. READ_VERIFIED：candidate全字段与intent/policy/versions精确相等；create-once policy+record/dir fsync成功后RECORD_DURABLE。
7. RECORD_DURABLE：完整history reference可用于本batch staging metadata；不再COPY/重算时钟/重新分配ID。

恢复读取任何PUT_DISPATCHED/COPY_DISPATCHED：持久operation HALTED与固定OUTCOME_UNKNOWN，保留整个body/journal/staging metadata/已知远端对象，无自动PUT/COPY/HEAD latest/list/删除。即使本次实际未发出也保守停止；测试明确两个“persist-dispatch后、RPC前”和“RPC成功后、版本持久前”窗口都HALTED。明确拒绝将HALTED重置PREPARED或换operation id重跑同一个原owner请求。NativeJournal corrupt/冲突也HALTED或启动失败，不能当absence；body存在性只按第8.1未完成状态需要检查，不能因已提交后合法cleanup删body而失败。

targets_frozen=true当且仅当prepared_manifest非null，冻结二者在同一次journal原子更新；after_manifest初始null，合法空tuple与null不同；after非null必须targets已冻、所有target RECORD_DURABLE且assignments完整。targets_frozen=false时不自动猜测还缺哪些文件、更不做final COPY。若仅PREPARED/STAGED且没有未知RPC，则是尚未提交的失败原batch，可持久ABORTED、保留native证据与原版本、回滚FS staging后允许新独立batch；不是重放/重捕获同一个已存在量化请求。含任何dispatch未知或原FS证据损坏则HALTED、保留现场并停止writer。正常commit只能在所有stage已成功、targets完整冻结后开始，因此恢复frozen=true的target必须至少STAGED，否则corrupt/HALTED。

恢复已冻结STAGED可按原staging精确版本完成COPY；COPIED可用新reservation重读同final version；READ_VERIFIED可exact create/readback同candidate；RECORD_DURABLE可继续metadata commit。恢复不得重新derive当前metadata/config/clock。metadata-only批次也冻结完整before/after manifest；无target合法且不调用native RPC。此处只指未完成OPEN operation所需的已知版本，按阶段精确COPY源/最终GET确认原保留与读取能力；不对已完成操作的所有旧版本启动时重GET。known version丢失不重发。失败取消只有在无final dispatch、全部已知的未冻结batch才可ABORTED，不能把未知结果取消成已回滚。

### 6.1 完整metadata manifest与提交判定

新增frozen `NativeMetadataManifestEntry(relative_path:str,byte_length:int,raw_sha256:str)`；path是相对ticker根的POSIX路径，UTF8<=4096，逐段拒dot/空/反斜线/绝对路径/ASCII控制字符，禁止symlink/非regular files；length exact nonnegativeI64；H小写64hex。before/prepared/after三个manifest均是按path UTF8排序的完整entry tuple，不存实际用户metadata正文。begin复制ticker时在实际workspace writer/schema fence内冻结before_manifest（target不存在为空），含整个原metadata树所有regular files；native-mode tree不得混入blob bytes，文件数/总字节数分别<=原policy.max_metadata_files/max_metadata_bytes，否则在任何本batchPUT前拒绝。prepared_manifest在commit开始、任何final COPY前对完整staging metadata树核定并冻结，绑定本批原metadata内容；它与targets_frozen同一次durable journal写入。after_manifest在所有target RECORD_DURABLE后由prepared原bytes与精确record refs确定性生成，原业务时间戳/字段不重算；先把全部patched metadata文件写入固定owner `operations/<batch_token>/metadata/<relative_path>` 并fsync/close，核完整candidate树等于after，再在journal一次冻结after_manifest+完整assignments；这一步必须先于改写staging树。此后逐文件从durable candidate tree原子替换staging metadata并fsync，全部staging==after后才FS swap。三个manifest条数/总字节上限相同；raw SHA验证完整文件，不canonicalize用户metadata改其语义。

冻结after之前逐owned metadata解析三类schema：source files[]、processed files+file_history、rejected files[]；本次target按确切位置投影应唯一等于该target的record ref/L/H/MIME；其余保留ref必须与before同位置相等且完整lookup有效；null旧文件可保留原null（不能native读成功），删除项必须在before存在且在after缺席，替换项必须为本次新target，不能凭空引入其他ref。记录本次 `assignments:tuple[NativeMetadataAssignment,...]`，精确字段`target_id:UUID,metadata_relative_path:str,filename:str,reference:NativeFileVersionReference`；一target恰一assignment、无重复位置，所有native新ref必须有assignment。metadata-only batch允许targets/assignments为空并保留原refs；record全集只与assignments投影相等，绝不能与ticker全体历史refs集合比较。删整document时按before→after差异生成完整delete_targets，仍只作index意图，不删版本。

恢复逐文件读取/计数/字节/hashes验证manifest（禁止只信目录存在）：target树==after且原staging树已移动、existing FS journal处于SWAPPED_TARGET或COMMITTED时，可判metadata已swap；target==before且staging==after时可按原FS阶段继续；target缺失+backup==before+staging==after且阶段BACKED_UP_TARGET可继续swap；其它不明确组合HALTED。恢复仅OPEN执行以下分流：targets未冻（prepared=null,after=null）才按第6节无未知dispatch的ABORTED规则；targets已冻但after=null时，必须先核原staging树==prepared，按每target STAGED/COPIED/READ_VERIFIED/RECORD_DURABLE已知阶段继续，不可ABORTED/回滚final版本；所有record durable后从原prepared metadata确定性生成candidate tree并首次冻结after。candidate tree尚未freeze的部分文件只能按同原bytes exact补齐，冲突HALTED；不拿当前target metadata生成。after已冻结不得重生成，即使补ref中途崩溃，staging每个路径必须恰为prepared或after对应bytes，key集合不变，允许从已完整核过after的candidate tree补齐未完成替换；其它bytes/HALTED。原staging缺失则须已达FS移动阶段，按完整after/backup证据裁定，不能自行重建原发布。metadata-only同样有prepared/after，空tuple合法不是未冻。若移动完成而对应FS journal尚未来得及写入，target==after且backup==before（before_target_exists=true）或before_target_exists=false+staging已消失，结合操作绑定FS journal和完整manifest可确认swap；不以相同当前文件某个sha或target存在单独裁定。metadata_committed必须最后在native journal持久，所有目录rename前后fsync父目录并保持原candidate/manifest不变；manifest可确认完整swap时绝不按旧generic异常finally回滚已发行index。

## 7. 真正贯通batch、元数据与读取

`_stage_publish/_store_file_s3`的native branch冻结body+intent并执行stage；返回FileObjectMeta仍只有尚未发布的final URI/L/H，native_history=null。不把staging VersionId写给final URI。普通Source/native reader不读取本batch未发布target：固定NOT_PUBLISHED，不能读latest/staging。以下明确接入实际SEC提交前计算，不等待implementation再作选择。

### 7.1 实际SEC提交前候选计算

新增 `BatchCandidateSourceReaderProtocol.get_source(handle:SourceHandle,name:str)->Source`，它只有计算输入职责，不是历史来源/量化authority。DocumentBlobRepository新增 `open_batch_candidate_reader(token:BatchToken)->AbstractContextManager[BatchCandidateSourceReaderProtocol]`；由同core创建私有NativeBatchCandidateReadSession（新增storage/native_batch_candidate_source.py），仅native模式返回本批session；普通模式流程传None并保持普通source读取。native请求必须实际active token对象identity相同，不能只比token_id/ticker字符串；每次get_source/open/materialize重核token仍active、本session未关闭、同writer lease live并在native_operation guard内读取。

真实调用链固定：sec_download_workflow.run_download_stream_impl 的实际begin token → SecPipeline._download_single_filing_stream新增显式keyword `batch_token:BatchToken|None` → run_download_single_filing_stream同参数 → host._blob_repository.open_batch_candidate_reader(actual token)。private host protocol同步改明确参数，不通过Any/extras/getattr。session在file_entries建成后、fiscal开始前进入，覆盖fiscal、upsert、6-K reconcile，finally在generator返回/取消前退出；session退出删除它自己的materialized副本，不删durable operation body。commit由外层在session退出之后执行。无batch且native模式固定错误，不能创建假token。

session只读取同core固定operations body_path；查已durable PREPARED/STAGED intent匹配handle+filename，核exactL/H+EOF/close后返回Source，Source.open返回完整BytesIO，materialize写session拥有的临时目录并返回Path，每次均校验session与token。读取在纯本地已冻结body上完成，无GET/HEAD/VersionId/record lookup；按policy.object cap，不冒称远端reservation。对本批未重下载而保留的旧file，必须在session创建时冻结其完整旧FileObjectMeta ref；可通过已发行历史reader精确GET并使用同batch NativeReadBudget/reservation，绝不能ordinary current GET。旧null ref不得候选fallback；native downloader若fast-skip/HTTP304命中旧null ref，必须在副作用前以MIGRATION_REQUIRED失败并要求一次显式新下载/overwrite，不能静默成功、自动把旧量化请求recapture。普通Fins独立新下载与quant原K不等同。

sec_fiscal_fields._resolve_download_fiscal_fields / _extract_download_fiscal_from_xbrl / _build_download_local_file_map增加明确 `candidate_reader:BatchCandidateSourceReaderProtocol|None`，native时只用session读取所有需用XBRL文件；materialize副本由session保持到整个fiscal提取结束。NativeHistoryError必须穿透该helper原Exception跳过分支，不可退化日期推断；合法内容无DEI仍沿原业务fallback。sec_6k_primary_document_repair.reconcile_active_6k_primary_document、_collect_candidate_assessments、_assess_active_6k_candidate同样显式传candidate_reader，调用BsSixK处理器前取得候选Source。native读取/预算/关闭错误必须穿透run_download_single_filing_stream原warn-and-continue分支，不能FILING_COMPLETED成功；真正计算业务不适用的原选择逻辑保持原义。已提交的非download reconcile调用显式None走正常历史source，不隐式访问别人的active batch。

### 7.2 三类metadata与历史读取

_commit_s3_batch native branch完成所有target到RECORD_DURABLE，随后严格按6.1先生成durable candidate metadata并冻结after，再在staging ticker目录内把每个匹配files[] entry的native_history改为精确reference（final_key→规范handle/filename匹配、L/H一致），并持久metadata。覆盖所有source、processed与rejected file写入路径，raw file_entries不能伪造已发行reference；它必须精确命中同owner record且路径/L/H符合，或由本batch发行。任何需要绑定的file缺target/record或有歧义整体失败；无前缀metadata commit。

全部staging metadata ready后沿既有FS swap/backup恢复顺序，metadata_committed之前不得清理原body。source files[]原来是file-entry dict，逐entry新增native_history；**processed meta.files原来是list[str]，保持该inventory，新增顶层file_history:Mapping[str,NativeFileVersionReference|None]，key集合精确等于files集合**，不能把processed strings错当SourceFileEntry。processed新增/移除文件时原子同步该map；Native commit按同一final_key把对应ref填入map。RejectedFilingArtifact.files同SourceFileEntry列表，写入 `.rejections/<document>/meta.json`，每entry保留native_history并按五段key匹配。普通源/processed/rejected upsert、list_files、get_primary_file、SourceFileEntry.from_dict/to_dict、FileObjectMeta转换、SEC/CN/HK file-entry builders必须保留同一个typed reference；不能有中间转换丢字段。

SourceFileEntry/FileObjectMeta新增 `native_history:NativeFileVersionReference|None`，只扩展文件存储metadata，不扩P04/量化wire。to_dict显式序列化ref的3个canonical字段，不让dataclasses.asdict产生不可JSON化UUID；from_dict对持久文件条目要求native_history键（null合法，缺key是MIGRATION_REQUIRED），拒partial/unknown reference。既有Any边界只保留原签名，不新增/扩散Any；所有新history校验/record/API用闭合类型。creation request可由明确builder填null，不能把缺旧持久字段当兼容读取。

`_FsSourceDocumentMixin.get_source(handle,file_meta)`：native policy启用时要求非null ref，先从固定owner registry查record，验证reference SHA/repository/store、final_key严格属于该handle+filename、file_meta URI/L/H以及recordcontent_type，再建 `NativeHistorySource`。不用current economic/source metadata替代record，不要求current doc目录仍在；因此一个原FileObjectMeta ref在后续覆盖/reset后仍可复读。引用者是否可作量化来源是另一层认证，不能因lookup成功升级权限。

`NativeHistorySource.open`调用同一core-held reader+固定record、host预算后返回caller-owned BytesIO；materialize先完整取得纯bytes再写caller-owned临时文件，并完整控制流清理。量化owner事务只接收所有这些临时资源关闭后的完整纯bytes，不能带Source/stream/path/mmap入锁窗口。普通模式仍建StoreFileSource；native模式missing/null/bad ref不fallback普通get_object。

fresh repository reload必须从metadata+immutable record重建同ref，无进程缓存依赖。读取历史时current final key已成别的版本、加delete marker或doc被reset都不改变原VersionId。SourceSync现有read→locator校验可继续工作，但其EvidenceLocatorV1仍不是native-history/tenant proof，本单元不冒称已改为历史量化receipt。

DocumentBlobRepository保持bytes职责，新增具体窄方法 `read_historical_file_bytes(handle:SourceHandle|ProcessedHandle,name:str,reference:NativeFileVersionReference,*,budget:NativeReadBudget)->bytes`，由同一core验证record和handle/final key后按VersionId读取，不增加Source接口、不接受任意URI/SQL/decoder。现有read_file_bytes对SourceHandle与ProcessedHandle两个分支在native模式都先从各自source files[]或processed file_history取得唯一ref，核handle/name/URI/L/H/MIME再消费同一历史reader，绝不让SourceHandle沿旧拼key/get_object路径。无active batch的每次调用用host limits构造一次读取budget；有actual同core batch读取保留的旧published file则使用同batch journal/budget，不能偷偷重置；若该位置是本批新未发行target，普通bytes API固定NOT_PUBLISHED，计算用7.1显式session。cn_download_staging.inspect_staged_blobs与cn_download_filing_workflow的PDF/Docling复用消费者对NativeHistoryError明确传播，不按FileNotFound/普通miss吞掉，也不取current GET；普通mode原义保持；source get_source/NativeHistorySource复用该真实reader路径。历史显式ref读取不依赖current目录仍存在，原调用者须持完整原ref及独立来源准入证明；本API仍不授予tenant/量化权限。若FileObjectMeta带非null ref而运行时未配置native policy，必须报错，不能降成普通current GET。

### 7.3 rejected归档与rescue完整接入

_FsMaintenanceMixin.store_rejected_filing_file使用同native stage owner、五段literal `.rejections` key；upsert artifact.files用actual FileObjectMeta refs/null，不forge/version猜测。Native commit匹配本地 `filings/.rejections/<document>/meta.json` files[]并写其native_history；policy/record与active源同一个历史owner，SOURCE与REJECTED location不能互换。

read_rejected_filing_file_bytes(ticker,document_id,filename)先取actual artifact并在files中唯一精确找到entry，再核五段key/URI/L/H/MIME/ref与同registry record，通过同历史reader精确GET，不再由三字符串重建current key直接get_object。缺ref/non-native配置下携non-null ref均固定错误；typed Artifact读/list不能因NativeHistoryError只warn并跳过。显式历史读取另新增maintenance方法 `read_historical_rejected_filing_file_bytes(ticker:str,document_id:str,filename:str,reference:NativeFileVersionReference,*,budget:NativeReadBudget)->bytes`，无需current目录，用原ref与五段context完整验证；FsFilingMaintenanceRepository与protocol同时实现该语义，不造转发兼容层。

rejected_6k_rescue现有读取分类与restore调用消费上述真实reader；复制回active source是新actual batch的新PUT/COPY/record，必须以新active FileObjectMeta ref构建entry，不能把rejected ref直接贴给active四段key；原URL/HTTP属性按原义保留。全clear可移除current `.rejections` index，历史record/policy/final版本永不随clear删；native delete target枚举所有source/processed/rejected before条目，完整index差异核验，零远端DeleteObject。stale active清理不擅自删除rejected归档。

### 7.4 native当前inventory与提交前存在性

native list_entries/list_files/has_filing_xbrl_instance不调用ListObjects/HEAD latest补全。无active batch以当前三类metadata index为唯一inventory，reset/delete后不存在的旧远端key不可再现；有active actual batch时，由begin捕获before inventory、当前本批完整store intents按final_key替换/新增、减明确index delete意图形成最终投影，source/rejected/processed位置严格分开。本投影仅表示当前/候选inventory，不表示每文件已发行source可读；未发行计算必须7.1 session。不能混用old current metadata或cache推断本批结果。

具体SEC下载的has_xbrl在file_entries建成前调用，native分支改为本filing完整file_results与保留before entries/明确delete的上述投影，再用原XBRL filename predicate判断；不保留旧 _has_filing_xbrl_instance_s3 ListObjects分支。首次新stage XBRL必须true，XBRL→reset→HTML-only必须false且普通list_entries无旧文件；原ref历史read独立仍可读。source/processed list_files同一投影保持ref/null语义，不拼远端URI猜inventory。普通mode维持原列表/存在性合同。

## 8. Commit、恢复、删除与资源生命周期

FS swap及existing batch journal只负责FS方向，native journal管理版本事实；重启首先按第6.1完整before/after manifest及既有FS方向journal判定staging/backup/target哪个是committed，再核本次assignments投影与RECORD_DURABLE全集相等（保留旧refs不计入本次投影），才可进入METADATA_COMMITTED。不能仅见target目录就当commit。若状态不一致/FS swap未知且原证据不完整，HALTED保留，不拿新current metadata修复原版本。

`ensure_batch_recovery`在普通remote_ops和generic orphan/backup清理前先发现所有native operation id；这些id的目录在native恢复结束前必须排除在generic cleanup之外，避免先删除证据。先处理已知native状态与原FS方向journal，再允许既有orphan恢复处理其它id。任何HALTED跨正常/native配置均阻止writer；曾启用native且仍有policy/records/operations而缺当前native配置时，普通模式也不得接管写入/回退读current；固定错误要求恢复正确配置。不能以关闭feature绕过原操作的HALTED。

native状态HALTED或commit前失败时：不得沿旧finally无条件shutil.rmtree(staging_root)删证据；保留native body、target candidate、staging metadata和backup，释放本次ticker文件锁，但宿主发现HALTED后拒绝后续Fins writer操作/新batch，已有reader仅可读已committed refs。不能继续写把同key旧未知请求盖掉。

METADATA_COMMITTED后cleanup可删本地原body、candidate metadata副本和本operation临时FS树；本版native远端staging版本有意保留，不调DeleteObject/Version、不做expiry GC，因此remote staging保留本身不是CLEANUP_PENDING。CLEANUP_PENDING只表示允许的本地清理失败；清理完成写DONE，不因保留stage把已committed source改失败。不能删final受保留版本、history record或policy，不触发version删除/expiry/GC。native模式下reset/delete只影响current index/目录，NativeDeleteIntent不发任何DeleteObject或DeleteObjectVersion；保留原bytes/staging/final版本。测试可从隔离fixture外部显式加delete marker验证历史读，但应用此模式不创建marker，因此也无模糊delete ACK重试问题。本版不提供历史GC或自动延长保留；过期后读失败仍不recapture。未解决cleanup状态不删native journal；本版可保留DONE journal，不以删除journal证明历史保留。

所有release/close失败原异常/控制流优先级依v7508，固定notes、不回显VersionId/对象键/凭证/SDK payload；对操作结果是否已持久化与清理结果分别记录。NativeHistoryError继承OSError、固定枚举 `MIGRATION_REQUIRED|NOT_PUBLISHED|CAPACITY|NOT_FOUND|INVALID_RECORD|CONFLICT|RETENTION_UNAVAILABLE|OUTCOME_UNKNOWN|CLEANUP_INCOMPLETE`，不能自动映射量化absence/PENDING/default treatment。库接口不添加通用retry/异常吞掉继续的seam。

### 8.1 恢复必须先按operation state分流

- OPEN：仅此分支执行第6.1完整before/prepared/after和FS提交判定。PREPARED/PUT_DISPATCHED/STAGED/COPY_DISPATCHED阶段仍需原body，COPIED及之后不再需要body作原SHA来源（intent独立H已durable、final精确读验证）；但原body可留至metadata commit供候选计算。stage缺失且尚需body时HALTED。after=null与after空集严格区分。
- METADATA_COMMITTED或CLEANUP_PENDING：已有持久commit事实，不再比较current ticker tree与旧manifest，不重开COPY/补旧FS目录；核journal内部、record/ref/policy exact一致后只清理属于自己operation的允许本地残留，不要求body存在。即使后续B已修改同ticker也不能触碰B；历史版本是否到期只在请求实际读取时报告，不启动时重GET全部旧版本。
- DONE：核journal/immutable record的内部绑定，不作远端RPC、FS提交判定或cleanup current tree；允许body/candidate树已不存在。journal可长期保留。
- ABORTED：仅已知未冻targets且无final dispatch的原失败batch；不重新发布、不重判当前ticker/旧manifest。可保留自身证据，或仅清理明确属于自己的已允许临时副本，不动后续batch。
- HALTED：继续阻止workspace writer；不得当absence、重置或借feature关闭逃逸。格式/record冲突同样错误；不能把终态分流当跳过immutable record内容校验。

测试A提交删body→重启、A→B同ticker→重启、ABORTED→B→重启：B current index完全不变、A原ref仍按原version可读、零重复COPY/零旧目录覆盖；COPIED/READ_VERIFIED/RECORD_DURABLE到after冻结前逐窗口恢复均继续原操作，不ABORTED。

## 9. 工作区schema迁移与旧状态

新增 `dayu/cli/workspace_migrations/fins_native_file_history.py`，runner按现有惯例注册，在init workspace advisory lock中仅此Fins迁移取得9.1同workspace EX fence；不拿WriterLease来假设local排他，也不把run.json/SQLite/PG等其它迁移包进Fins锁。业务metadata第一次读取前先非阻塞EX成功，否则目标业务文件零修改（稳定锁文件首次创建可发生）。迁移只对owned source与rejected meta.files每entry新增native_history:null；processed files字符串inventory不变，新增file_history映射每原filename到null；新增格式marker `.dayu/fins_history/format.json`=exact schema `dayu.fins.native-history-format`,version1。已有非null完整验证，不覆写未知版本/损坏数据。迁移不GET/HEAD/复制用户对象、不为旧数据合成version/ref/历史record，不动原EvidenceLocator/PG行/原source hash。

### 9.1 实际覆盖全mode writer的schema fence

新增storage/workspace_migration_fence.py。稳定锁文件 `<workspace.resolve()>/.dayu-fins-schema.lock`（不在可能尚未出生的.dayu内）；拒symlink/非regularfile/非当前UID，0600。manager按canonical workspace path进程共享actual fd、Condition/RLock与SH refcount，不能多层各开fd导致flock自冲突；持有handle必须strong owner，最后一个成功释放才unlock/close，失败或未知状态阻止本workspace新writer/migration并保留actual stream。每次公开writer入口先取得SH并覆盖完整RMW与本地/远端副作用；POSIX真实flock LOCK_SH，Windows复用现有EX后端保守串行（文档说明该平台普通跨进程writer串行）。dayu/file_lock.py新增具体shared acquisition入口及_POSIX协议LOCK_SH，不改现有EX调用语义，不新增cast/Any。EX迁移若当前进程SH refcount非零立即失败，不等待/升级；其他进程竞争也nonblocking fail-fast；不能在持SH时升级EX。迁移失败释放遵循同异常/控制流优先级，不能伪称已释放。

全锁序固定 workspace schema fence → recovery lock → ticker lock → native WriterLease.native_operation（只在native）；begin_batch先拿schema SH再recovery/ticker，stage/commit持本token ticker后才native guard；恢复需要同样先recovery/ticker再native guard。source/candidate只读guard不再获取ticker/recovery。不同线程不得反序先持native guard再等schema fence/ticker/recovery；迁移仅EX不取writerlease/recovery/ticker。SH在进程内可复入（同workspace refs累加），EX持有时同线程也拒new SH，不通过RLock假装迁移/业务可同时执行。POSIX同workspace不同ticker writer仍可并发；不能用全局EX简单替换SH改变其并发。

明确SH入口：_fs_company_meta_core.upsert_company_meta；_fs_source_document_core.create/update/delete/restore_material和create/update/delete/restore_filing、reset_source_document、replace_source_meta；_fs_processed_core.create_processed、update_processed、delete_processed、mark_processed_reprocess_required、clear_processed_documents；_fs_blob_core.delete_entry、store_file；_fs_maintenance_core.save_download_rejection_registry、store_rejected_filing_file、upsert_rejected_filing_artifact、clear_filing_documents、cleanup_stale_filing_documents。每入口明确with，不用generic decorator/动态方法包裹/额外payload；private _impl不作公开同步入口。

infra.__init__在任何mkdir前短持SH；ensure_batch_recovery和recover_orphan_batches(dry_run=False)、upsert_filing_manifest/upsert_material_manifest/upsert_processed_manifest在任何读改前持SH。begin_batch取得持久SH handle，保存在core._active_batch_fence_handles[token_id]，覆盖整个token生命周期直到commit/rollback所有journal/远端清理/目录清理/ticker释放的最外层finally，不能begin返回即释放。begin失败先清理证据/释放ticker再释放SH；native HALTED保留证据但结束本次活动token和SH，新的writer将被HALTED规则拒绝。standalone直接repo与core mutation同样走此共同入口。纯getters不新增写锁。恢复private helpers只能由已持SH的上述入口抵达。

升级前不遵守本协议的旧进程与外部直接写目录的程序不受advisory fence控制；部署步骤必须先停止旧版本Fins writer并用实际进程/服务停止结果检查，再执行新init。新代码自动测试证明的是遵守协议的local/S3/standalone writer与迁移排他，不能声称任意外部程序已被OS禁止写。测试持actual SH的子进程/batch与EX迁移竞争，目标metadata全量SHA不变；释放后迁移幂等成功；RMW读发生于SH内部、batch跨await/取消不漏锁，故障unlock/close不允许新owner出生。

已有普通remote_ops journal不转成native历史journal，不从其final_verified伪造history。当native模式启动发现未完成普通remote_ops或old FS pending batch，拒绝native writer启动，先使用既有普通模式恢复流程；不会在new native owner里兼容解读旧发布状态。旧源native_history=null在新history模式显式不可准入；只能未来新发布产生新native refs，不能用于悄悄重新捕获某个已存在原量化请求。普通模式仍不声称任何历史保证。全部schema迁移/失败路径有测试。

## 10. 允许文件与分片顺序

精确生产allowlist（已有改动只允许本单元增量，未列文件需回controller重审）：

- 新增：domain/file_history.py；storage/native_history_settings.py、native_history_records.py、native_history_journal.py、native_history_source.py、native_batch_candidate_source.py、workspace_migration_fence.py、s3_native_versions.py（均在dayu/fins下）；dayu/cli/workspace_migrations/fins_native_file_history.py。
- 修改：dayu/fins/domain/document_models.py；dayu/file_lock.py；dayu/fins/storage/s3_file_store.py、_fs_company_meta_core.py、_fs_maintenance_core.py、fs_filing_maintenance_repository.py、_fs_storage_infra.py、_fs_storage_core.py、_fs_repository_factory.py、_fs_source_document_core.py、_fs_processed_core.py、_fs_blob_core.py、_fs_storage_utils.py、writer_lease.py、repository_protocols.py、fs_document_blob_repository.py；dayu/fins/pipelines/sec_download_persistence.py、sec_download_source_upsert.py、cn_download_source_upsert.py、cn_download_staging.py、cn_download_filing_workflow.py、sec_pipeline.py、sec_download_workflow.py、sec_download_filing_workflow.py、sec_fiscal_fields.py、sec_6k_primary_document_repair.py；dayu/fins/rejected_6k_rescue.py；dayu/services/startup_preparation.py；dayu/cli/workspace_migrations/runner.py。
- 文档：dayu/fins/README.md、tests/README.md；仅若startup env示例属于配置职责则dayu/config/README.md对应当前真实行为。根README只加必需启用/迁移操作，无未来功能宣传。
- 测试新增：tests/fins/test_native_file_history_models.py、test_native_file_history_records.py、test_native_file_history_s3.py、test_native_file_history_batch.py、test_native_file_history_source.py、test_native_file_history_lifecycle.py；tests/cli/workspace_migrations/test_fins_native_file_history.py。
- 已有测试修改：tests/fins/test_s3_file_store.py、test_store_source.py，tests/integration/investment/test_fins_s3_blob_repository_minio.py，tests/cli/workspace_migrations/test_runner.py；明确追加既有fixture/tests：tests/fins/test_sec_pipeline_download.py、tests/fins/test_sec_pipeline_download_stream.py、tests/fins/test_sec_pipeline_rejection_registry.py、tests/fins/test_storage_split_repositories.py、tests/fins/test_delete_entry_staged_delete.py、tests/fins/test_sec_6k_primary_document_repair.py、tests/fins/test_rejected_6k_rescue.py、tests/fins/test_active_6k_retriage.py、tests/fins/test_writer_lease.py、tests/fins/storage_testkit.py、tests/fins/test_storage_batch_recovery.py、tests/fins/test_storage_cross_process_recovery.py、tests/fins/test_cn_download_workflow.py、tests/cli/workspace_migrations/test_runner.py；仅限新schema/ref、candidate reader、schema fence实际边界变更，不删旧业务assertions。出现本清单外文件需Root重新冻结并修正当前slice allowlist后再写，不能任意改全test tree。
- plan/review/implementation/fix/control artifact写docs/reviews，与用户preexisting unknownroot报告隔离。

### S1 纯model、policy和create-once record owner

仅允许新增domain/file_history.py、storage/native_history_settings.py、native_history_records.py及新tests/fins/test_native_file_history_models.py、test_native_file_history_records.py；文档只相应Fins/tests README真实实现。实现第2/3节全部值类型/strict canonical codecs、预算、policy/env parser、有限manifest/intent/journal的typed data（journal文件I/O留S4a）及create-once/有界record/policy读写。无document_models schema/迁移/host/SDK/仓储接入提前修改。预先定义pure structures作为accepted后续slice依赖，不能独立宣布history能力完成。

验证两new test modules：exact keys、类型/Unicode/UUID/H/date/VersionId/overflow、policy arithmetic/cap、L+1预扣不退款/线程并发reserve、最大metadata/attempt/manifest合法域canonical roundtrip、duplicate/unknown/malformed拒绝；create-once并发first-wins、逐byte idempotence/conflict、link/fsync/close每窗口故障保留、O_NOFOLLOW/UID/regularfile/EOF保护。pyright同5文件，whole新production modules各>=80%。S1 artifact与双代码审查0/0/0后仅本unit增量checkpoint。缺contract必须回Root改plan，不把future wiring标完成。

### S2 S3原生version/retention/budget API

依赖S1。仅s3_file_store.py、新s3_native_versions.py、新test_native_file_history_s3.py与已有test_s3_file_store.py。实现第4/5节native client显式凭证configure/API、资源关闭和protocol；此slice不改startup或启用feature。测真实boto向loopback fault HTTP server只发一次、精确VersionId/CopySourceVersionId、COMPLIANCE与EOF/关闭取消、候选读不依赖registry但SDK spec闭合、超cap前零GET/spool、两个actual client owner完整清理。旧S3行为原tests回归；pyright全部4文件，各modified production全模块>=80%。不能只将helper返回值当接入完成。

### S3a 全模式schema fence

依赖S1；新增workspace_migration_fence.py及test_native_file_history_lifecycle.py，修改dayu/file_lock.py、第9.1精列五mixins和infra入口，只加fence/生命周期不引入native stage或metadata新schema。已有storage_testkit、batch/cross-process/writer_lease受影响fixture按本allowlist更新。实际子进程local/S3/standalone writer持SH时EX失败业务metadata不变；batch跨await终态、异常/RMW读顺序、refcount/EX禁止升级、Windows安全串行与释放未知owner均测。pyright/各production>=80%与独立代码review通过后checkpoint。

### S3b 文件metadata新schema与一次迁移

依赖S3a；document_models、utils/source/processed/maintenance转换、三pipeline file-entry builders、migration新module及runner、新test_fins_native_file_history.py、既有test_runner/storage_testkit与source/processed/rejected fixture。实现第7节三类ref序列化和第9节null-only幂等迁移。历史记录没有真实发行时仅null，禁止造VersionId。native feature尚未接通；普通模式也按新格式，由init迁移旧状态，不兼容读取缺字段。实际EX先于metadata读取，跨进程竞争/损坏/幂等/zero provider RPC测试。pyright/各modified module>=80%和独立代码review后checkpoint。

### S4a Native journal持久状态机

依赖S1/S3b；新增native_history_journal.py和test_native_file_history_batch.py，仅实现exact operation codec、同reader/writer容量域、读reservation持久化、body candidate owner、dispatch/已知恢复状态、before/prepared/after三个manifest/assignments验证。无真实SDK/host激活。最大合法metadata/attempt状态可fresh reload；nullable状态矩阵、每write/fsync/close中断、无冻targets不得COPY、未知dispatchHALTED且不可重置、manifest保留A新增B/metadata-only/删除/替换oracle全部验证。各module>=80%、pyright、独立代码review/checkpoint。

### S4b 实际batch发布、manifest与历史reader

依赖S2/S4a；infra/blob/source/processed/maintenance、factory、repository_protocols、fs_document_blob_repository、fs_filing_maintenance_repository、新native_history_source.py与native_batch_candidate_source.py，新增source tests并扩batch tests。实现第6/7/8节全publish→record→metadata→fresh reload→exact GET；all targets record durable后冻结after_manifest、FS swap、原ref复读。guard/SH/ticker顺序正确、known/unknown每crash window、generic cleanup保护、native delete index-only、无模式fallback、候选actualtoken/epoch关闭均验证。native feature不在production startup启用。pyright/全模块coverage/review/checkpoint。

### S4c 实际SEC/CN/HK/rescue和startup启用

依赖S4b；明确修改SEC workflow/pipeline/fiscal/6-K、第7.3rescue、startup_preparation及必要source file-entry builders；对应本allowlist实际pipeline/rejected tests和startup lane回归。token从实际begin穿透，session scope在commit前关闭；刻意冲突fiscal/旧key证明消费新body，6-K真实处理；读取错误不能date fallback/warn伪成功；rejected归档→读取→restore新active ref；native client configure失败owner完整清理。此slice才在真实startup读取新env并装配policy/lease/samecore；无P04/tenant/EvidenceLocator authority升级。pyright/各modified module>=80%、独立代码review/checkpoint。

### S5 Native integration和aggregate review

依赖全部前序。隔离MinIO临时bucket的完整publication→metadata→fresh reload→key overwrite→原ref GET、delete marker/reset后原ref复读、COMPLIANCE删除拒绝、known recovery/unknown HALTED/create-once故障验证。只给fixture新对象设保护，不写用户bucket/策略。真实依赖+aggregate deepreview完成前整个unit不accepted；十shape/issuer/tenant/owner/88表及原全业务验收仍OPEN，原goal保持active。

## 11. 验收与真实命令

每slice需implementation artifact、受影响tests、pyright与whole-module coverage>=80%，独立代码review及finding修复/re-review；新模块没有排除新增失败分支来抬coverage。用source目录+具体include测量，避免cov预导入模块改变import顺序；保留collection/config错误与执行结果区别。

精确S1命令：`source .venv/bin/activate`后运行 `pytest tests/fins/test_native_file_history_models.py tests/fins/test_native_file_history_records.py --noconftest -q -o addopts='' -p no:cacheprovider`；`pyright dayu/fins/domain/file_history.py dayu/fins/storage/native_history_settings.py dayu/fins/storage/native_history_records.py tests/fins/test_native_file_history_models.py tests/fins/test_native_file_history_records.py`；coverage对上述三个production完整文件逐个核>=80%，不靠只测helper子集。后续slice依各自边界使用第10节精确列出的测试文件。S1–S4 unit命令以新6个tests/fins模块和migration模块，加原S3/StoreSource受影响测试为核心；`pytest ... --noconftest -q -o addopts='' -p no:cacheprovider`仅用于不依赖conftest的纯单元。需要conftest的现有lane必须正常收集，不能用noconftest伪造通过。pyright覆盖所有修改production/test文件，原有范围内错误同步修复但不扩无关scope。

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
| `/Users/wsk/workspace/dayu-agent/dayu/file_lock.py` | `d8e95986acc4dd69d959860870d562620fcd47496d84bc56e5b3ab8c1af723a1` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_company_meta_core.py` | `111aed8f7e6d25a566b99511ffbb351c116e32394c76acbc356b48c230b9155b` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/_fs_maintenance_core.py` | `4b2539e59db0bbc7ad7b221433f651b049f1d34864760a09efdb1755b66caac6` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/fs_filing_maintenance_repository.py` | `21862e8c31ee7d07cd1a1e84221a466f54d25a21cc8d46e0be45125d197b4f04` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_pipeline.py` | `edcfa2f43d1ba13f52ba3bbb175f21672f33e8815fcc2ac411de0ff8fe797a78` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_download_workflow.py` | `96ed6634fe083965950c1e281d570ad83485975e39b3d2ba0310f517e213cca4` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_download_filing_workflow.py` | `54849764994743f75f593752ff8f555304911c46ca8008662343b4610c67d9e1` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_fiscal_fields.py` | `f2ea43ab2b729f95b07a8f21dfe21b3e20417c8314c9e65603193643615425c0` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/sec_6k_primary_document_repair.py` | `4af6b8c44f43f3b0a27a2e713b4fd48d3fa02e3461fd74f865fbf855b6fb1910` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/rejected_6k_rescue.py` | `8c54f095b1df02b254816ab509939ac3cd2ab3f2e81b060a558fdda2c509dd4d` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_sec_pipeline_download.py` | `4075c2a58871a998fe8d451b92dae756e65a39b6735b3787cde74310f7285426` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_sec_pipeline_download_stream.py` | `41d46440e95d1e2b457ab7abe3c203ea67ae6e63da38a8e2fecee4e653bde473` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_sec_pipeline_rejection_registry.py` | `f3e2794193c598d7346d2f903c543ad2d495d043e89e0eb778211650694de09e` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_storage_split_repositories.py` | `3bf53d2336d8d8133c3fd334d7d9eee8d526256fb81e97417401c6ded3fcc0d5` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_delete_entry_staged_delete.py` | `fc0395b32ba690fd31634d744e561a9a58e430bbb9ef6b201a0b2408eec37f6a` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_sec_6k_primary_document_repair.py` | `b4559efa903b34fea2cc723817fbfcb2dee70d39b94743874f890b970552f2a0` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_rejected_6k_rescue.py` | `15dbc18cfd6473a22e81c68cd083b4630fbe20d22bd73984ca8e8e11b66b7bfc` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_active_6k_retriage.py` | `2f5f43390649dafa06989ac89cc84e88ba55b4b52d6d7d0790e70d74c9354ee2` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_writer_lease.py` | `d1609f10b1f228c9e7314783615d39c12f67ed74079ff00baea6fb1c5bc3068c` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/storage_testkit.py` | `bb9d288a1a55015303f106f601033afdb87b91fa6a73117b1cbe0ef3f2ccc6ee` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_storage_batch_recovery.py` | `d27d6ab38072197532907b25eab066cc79e9c73f05357d461b91be2c245b0027` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_storage_cross_process_recovery.py` | `4c78347bee7af39304706b6729ae9a0a5f7c8d8d4fca3f9698a90a06e08a168f` |
| `/Users/wsk/workspace/dayu-agent/tests/fins/test_cn_download_workflow.py` | `b125e4a6a8063a7d7c36609f0436d127561dd3116ffc20cffa4d2eea1c372bf6` |
| `/Users/wsk/workspace/dayu-agent/tests/cli/workspace_migrations/test_runner.py` | `91754e4edcbdf107e5bd3e9d4f59f42a9bd869075f043cb4fc4d0e126b52020c` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/storage/s3_settings.py` | `e3df3c01a707823700aa437c1f8a68cf1c178c9679c591943dfbe8a435ea0101` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/cn_download_staging.py` | `c4902817100474fd5fb284bec5ab16bfdc199967c656180b4fb491fcb4957aef` |
| `/Users/wsk/workspace/dayu-agent/dayu/fins/pipelines/cn_download_filing_workflow.py` | `f1991d7753764eee03713d96b5a65b76b6fa333fe044fe533c64190f43dee55b` |
