# Fins Native File History：剩余 S4a 一体化 completion plan v2

**DRAFT_FOR_INDEPENDENT_DUAL_REVIEW_NOT_CODE_AUTHORIZATION。** 本稿整合父 v8 剩余 S4a，不另拆逐 helper 微计划。本版按 Root 候选裁定整合 G1 时间分层、G2 新 token-span 字节规范和 G3 局部终态窄 CAS；它们仍待独立双审，不把新增规范伪称为父源已有实现。当前预算 soleauthor gate 不变。实际预算代码未读取；其独立接受及 final-disk 新冻结是未来 coder 依赖，不阻本次规划。

## 1. 身份、边界、实际基底

冻结：`fins-native-file-history-S4a-remaining-completion-plan-authoring-freeze-20261022-v1.json`，12282 bytes，SHA256 `8fbddf3106eb673d1ef42f29687781b6f9e4e344cae58dde283adae04937a417`。旧冻结全部11 input pins、17 protected source pins、3 README pins均核验；重复路径仍逐条核验。SOURCE AGENTS 已读；本任务明确 docs-only，代码测试/README同步属于未来实现门，不在本轮执行。CONTROL 上级未发现额外 AGENTS。新 v2 Markdown 与 owned 目录在首次写入前均不存在；v1 和 Root 裁定文件保持原字节。

v2 authoring freeze：2573 bytes / SHA `99fe8e6c9a04b4d166c25e3596dedc2bfbcc8e2c4b1a6690fc33b5c2ebc04c0c`；Root 候选裁定：4297 bytes / SHA `aa5def39427f16fc9e2e2ca6f79c3eef3a0a56b7f67772e7fee06ba6892cb66e`。新增 FS 三源：`_fs_storage_infra.py` 111401 bytes / `8d0af107772d22a9eba514f9d7df6dc754a1d078df5a607d9f3ce313b216e2eb`；`document_models.py` 21110 / `411c27fd5aad96e8d13b7054af33545e0ddaa1399f6d8ceafe6434e181598008`；`fs_batching_repository.py` 1918 / `6d98e7edc6ce0469d96fab768e927eaecd497b3365a847a09c46ad4f786f4c2e`。旧31+新增3全部重核，另核v1/freeze/Root裁定三份衔接文件；实际预算候选无论可变或已冻结均不读。精确原文 span 与所有 pins 见 owned source-spans.json/input-pins.json。

实际稳定 journal 为 accepted-before-oracle-subset-v1 的151484 bytes / SHA `6a3d3851e998261102a0b1f8d02654caa8ff2f5fe8676b81f39c8724961c606b`；test 为243169 bytes / SHA `3c15745fd7ecb9c6f814d136d099775a4217f51f01d4a2ce8eb6fb8dd42ae0b7`。checkpoint SHA `3741d3d6e6def6b69d71b80e97860b9dbf5615c462eff491e19fa452e5f420e4`只接受 private before oracle subset。budget v3 SHA `5cb603295dfd0391ff84115af9c896f673583466cd31658a5905bf84bc473a25`、acceptance `ddcc8715fdd5bab4329f3d7de1127f93a2b7536ce118622394c59a23f07d8703`是已审计划。旧 remaining inventory 只 advisory，里面“oracle candidate”已过时，不作实现事实。

父 v8 SHA `5d174d83249f34ac3ad1a233b21a1582b98839082b9a02fc2c322a66a8434404`、v3 SHA `6d97bb821798f9c66c189dce68993d083d517b849c0b3bebbdcaf0c001f347ff`为要求来源。完整绝对路径及 bytes/SHA 保存于 owned `input-pins.json`。只写本 DRAFT 与 `workspace/tmp/s4a-resume-20261022/S4a-remaining-completion-plan-author-v2/`；不写 source/test/README/controller/index/HEAD/旧计划，不调用 SDK/PG/network/config/credentials/NAS/其他 agents，不运行产品测试。

目标代码边界仍只 `dayu/fins/storage/native_history_journal.py` 和 `tests/fins/test_native_file_history_batch.py`，由未来新 handoff 授权。本稿不自授此权。现有 codec/body/CAS/before oracle/budget已定责任保留；S4b真实guard、物理成功、FS swap；S4c接线；S5依赖验证都不冒充本地 S4a成果。

## 2. 一体化责任映射和真实接口

| 父要求 | 实际已存在基底 | 本 work unit 补齐 | 证据组 |
|---|---|---|---|
| v8§2–3 exact P1 codec、policy bootstrap、COMPLETE双向配对 | journal:935–1072、2723–3054；domain:1293–1442 | 复用，不另 wire；各新入口完整重验 | T1/T2 |
| v8§4 body先于PREPARED、排序、dispatch禁跨级 | journal:3177–3761 | 保持；补 delete/首次 prepared/after/终态局部合法边 | T2/T5 |
| v8§4 READ_VERIFIED→RECORD_DURABLE | S1真实publish/read APIs | `publish_record_and_advance`，双deadline、exact record及CAS | T3 |
| v8§5 candidate文件/完整树 | accepted body所有权+before稳定扫描机制 | 两个父已命名 metadata APIs | T4 |
| v8§4–5 prepared/after/assignments | manifests只是domain结构，公开CAS目前拒变更 | 三树/全出现位置oracle、首次冻结CAS | T5/T6 |
| v8§4恢复/v3§6.1/8.1 | read_operation与停止边 | 按状态先分流；MC/CP固定残留absence窄CAS；无RPC/FS移动 | T7 |
| v8§6所有故障/BP2 | `_merge_cleanup_error`、`_replace_cas_bytes` | 新资源路径同规则；响应未知不可继续 | T8 |
| v8§7验收及后继 | 原测试为已接受subset | 完整模块/覆盖率/静态/双审；后继责任明确 | T9 |

父已命名的新方法精确不变：

```python
publish_record_and_advance(expected: NativeHistoryOperationV1, target_id: UUID) -> NativeHistoryOperationV1
write_metadata_candidate_file(operation_id: str, entry: NativeMetadataManifestEntry, owned_source: BinaryIO) -> None
verify_metadata_candidate_tree(operation_id: str, expected_after: tuple[NativeMetadataManifestEntry, ...]) -> None
```

实际依赖：`NativeHistoryRecordStore(workspace_root:Path,policy:NativeHistoryPolicy,*,create_directories:bool)`；`publish_policy_once(policy)->str`、`publish_record_once(record)->NativeFileVersionReference`、`read_policy(policy_id:UUID)->NativeHistoryPolicy`、`read_record(reference)->NativeFileVersionRecordV1`（S1:108–267）。`decode_file_metadata(raw:bytes,*,location_kind:NativeFileLocationKind)->dict[str,JsonValue]`（metadata:278）只严格解码，不用 upgrade 在读取时补字段。record 没有 ticker/location_kind；用真实 final_key 和每次出现的位置证明。

以下为**拟新增 private helpers**，不是现有 API，不导出 public DTO/路径/枚举/flags：

- `_validate_persisted_references(operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None`：核可由 journal枚举的record/ref/policy，不读取current；读历史允许已过期。
- `_validate_prepared_freeze(expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None`：原before及固定staging精确证据、目标集合闭合。
- `_validate_after_freeze(expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None`：完整三树差异与assignment/readback/deadline；无raw caller参数。
- `_patch_metadata_reference_values(raw: bytes, location_kind: NativeFileLocationKind, assignments: tuple[NativeMetadataAssignment, ...], *, byte_cap: int) -> bytes`：单文件纯有界结构span变换，caller已把assignments按该文件筛选；内部仍核filename/唯一slot；byte_cap由同owner按有效P1/P2剩余额度计算，非caller来源证明，规则见6.3。不接受Path，不写盘、不发record，也不证明传入raw来源。
- `_local_cleanup_absent(operation: NativeHistoryOperationV1) -> bool`：仅private同锁固定根观察；bool只在同一次终态CAS栈内消费，不能来自caller、缓存或跨调用返回能力。
- `_validate_recovery_evidence(operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None`：只按§8核本地证据；返回None不是RPC/FS继续许可，不新建“已获guard”布尔。

它们只在已有store锁和内部已验证P1下调用。树扫描的低层fd/raw helper可模块私有复用；不让上述方法接受任意caller Path。若需要聚合投影，私有数据仅为有界 `dict[tuple[str,str], NativeFileVersionReference | None]` 等显式类型，逐次record读回不以dict命中提前退出；不持久新schema，不用Any/object/cast/type-ignore。

## 3. 共同事务、容量与写入原则

一次入口从读P1、完整expected encode/decode冻结、磁盘canonical比较、全部oracle、构造updated、自校验、末次比较、替换、全部close到return，保持**单次不中断RLock**。caller Mapping只采样一次，以解码副本执行。目录fd/文件stat绑定沿actual CAS，不以mtime作为内容证据。`_replace_cas_bytes(path,expected_raw,updated_raw,current_stat,directory_fd)->None`（3691）仅是耐久内核；外层负责目录成功close和语义。内部可以共享“精确磁盘比较+写入”低层流程，禁止把校验布尔/任意updated注入通用公开bypass。

`replace_operation`的read_attempts永不变，public入口仍不产生STAGED/COPIED/READ_VERIFIED/RECORD_DURABLE或OPEN→METADATA_COMMITTED。新结构动作采用显式独立判别，旧 `_cas_action` 所允许的动作保持；不能在原函数末尾加“合法domain即可通过”。每调用只一个动作：一个delete追加、首次prepared整体冻结、首次after+assignments整体冻结或§7已提交事实上的一个合法终态推进。不是同时追加target+delete+after。noop、stale、修改已冻字段冲突。

原P1每次真实S1读取，核canonical/hash、repository/store/endpoint/region/bucket；P2仅用于本次新动作较紧准入，不能改P1身份或历史bytes。历史读取/终态校验使用P1，不因P2收紧判损坏。新metadata/file/record动作按 min(P1,P2) 的相关 object/targets/metadata files/bytes cap拒不适配；不重算旧retention。政策变更不允许改变backend。P2更长retention能否继续整batch由S4b配置准入负责，本地record/after仍必须now<原retain_until。

文件L exact int非bool、0..I64；manifest路径UTF8≤4096、拒绝对路径/dot/空段/反斜线/control；统一构造既有entry验证。计数/总L用减法前置检查，扫描entry上限沿 `_before_entry_limit` 的受检 `5*max_metadata_files+4`；树深度由四类布局限定。新结果仍经P1 operation cap/depth/node/encode→decode；不截断、不把正文塞journal。metadata单文件≤有效剩余总cap；流读只持分块，strict文件需要保留该文件完整bytes，最大≤min metadata byte cap；比较时分别持prepared与candidate的单文件raw，G2另持expected输出及有界解析/结构栈，峰值为常数倍单文件cap；绝不整树复制raw。JSON解析仍受严格codec，unknown文件只流hash，不错投文件codec。

budget v3的双重全重放、同budget/token、B2 OPEN-only活动batch、B3本slice RESERVED/FAILED拒新reserve全部保留。actual预算代码接受后基于freshfreeze复核私有内核签名和所有权；不猜其代码。旧owner真实退出后新ordinal、普通DONE历史GET、typedFAILED与publication COMPLETE均是S4b义务，不以本稿永久关闭这些路线。

## 4. record publish + advance：唯一S1成功入口

1. 同锁拒readonly/poison；target_id必须非nil UUID。读取实际operation/P1，完整expected相等；仅OPEN、targets已冻、目标已持久READ_VERIFIED、record_candidate非null；所有身份保持。遇dispatch未知阻断。完整codec要求此target恰一COMPLETE、target_id相等/ref=null、reserved=L+1/actual=L，反向无孤立/重复COMPLETE。S4a不从COPIED/旧ref COMPLETE构造candidate。
2. 从目标candidate取真实record；domain对intent全部key/version/L/H/MIME/time和operation/P1已有检查，仍完整canonical encode并对expected冻结副本使用。S1发布owner以原P1构造，不能用self当前P2 owner发布P1 record。实例化真实S1之前先核P1/backend/expected及UTC `now < retain_until`，避免错误先创建目录。不能用caller now、缓存时间或改recorded_at。
3. `publish_policy_once(P1)`成功（包括existing分支目录fsync/close），核返回hash；`publish_record_once(candidate)`成功取得reference；`read_policy`及`read_record(reference)`重读并比较canonical完整字节/字段/hash。S1:355–407以temp+link create-once，已有不同bytes CONFLICT；已存在文件也要完成当前调用目录耐久，不靠“看见record”。任何失败不写RECORD_DURABLE。
4. 第二次UTC now检查在所有S1门之后、journal转换之前。若到期，保留刚发布record、原READ_VERIFIED；报RETENTION_UNAVAILABLE，后续本operation发行阻断。不声称record已回滚，不删policy/record。拒返回成功，即使S1已完整耐久。
5. 仅将该target target_state替换为RECORD_DURABLE，candidate和attempt及其它字段不变；P1 encode/decode再次检验。末次expected CAS+kernel+close完成才返回updated。若先有record后进程崩溃，fresh READ_VERIFIED仍可在期限内重新S1 create/readback同candidate；若journal已RECORD_DURABLE，恢复只readback，公开publish方法不把该状态当新转换。调用者响应未知后必须fresh读，不能根据内存重做SDK。

S4b必须先以同真实S2正常返回bytes/token，在一次替换中写COMPLETE+READ_VERIFIED/candidate。synthetic测试可造合法历史wire供本方法测S1门，但不证明GET/EOF/close发生。这里只实现从已持久成功证据到本地record的耐久门，没有新successreceipt/guardflag。

## 5. metadata candidate文件与整树

固定路径仅 `operations/<op>/metadata/<entry.relative_path>`。`write_metadata_candidate_file`入口即接管owned_source关闭责任，甚至参数/readonly/state拒绝也关闭；源必须BinaryIO语义，read每次返回bytes、请求有界、真实EOF probe，L/H逐字节核。source成功close必须发生在发布final前；任何失败不link。新文件采用同目录O_EXCL 0600 temp、短写循环、file fsync、成功close、inode/raw复核、no-replace link、目录fsync/readback/close；新目录0700并父级耐久，所有出生fd/iterator在关闭前先转移owner槽。不能从body路径机制误用`.body`后缀；temp命名限定本owner且不进入正式manifest。

只有OPEN已冻、所有targets RECORD_DURABLE、无after或已冻同after的核验场景才允许候选写；首次写前prepared固定staging需可验证。空targets合法。参数entry本身不提供“来自prepared”证明，文件写成功只证明本地原bytes，最终after gate必须另外完成§6。after已冻时只允许entry精确属于after且final已存在的exact幂等核验，不凭此补造/改写已冻树；缺失进入恢复缺证据，不从caller重建。未冻after时部分candidate可逐文件exact补齐；同path不同bytes冲突不覆盖，禁止把孤立candidate当新的元数据来源。

existing final分支对source与final完整有界比较L/H/EOF，两流及目录close成功、目录fsync才幂等；只比较hash不够证明source已完全消费。合法owner temp/final同inode双名仅在证明本owner固定命名、exactbytes、链接数量精确时识别并保留；未知alias或旧temp不擅自清理。核所有祖先绑定、nofollow、同UID、regular、0600；这套private权限仅candidate根。portfolio和repo_batches普通metadata目录沿既有scanner允许同UID普通mkdir模式，不机械要求0700/0600；拒symlink/多链接/非regular/替换。

`verify_metadata_candidate_tree`不接受任意root。取得operation/P1并验证expected_after的typed完整tuple/count/total/sort；完整扫描candidate，包含未知文件、顶层meta/registry，L/H/EOF/close后exact tuple相等。无候选根不同于合法空树；空after须建立/验证真实owner空candidate根，允许固定空结构filings/materials/processed。空tuple没有file-write可建立根，故拟在首次after结构动作内、完整空prepared/空after与OPEN准入通过后，由private owner setup创建并fsync/close固定空metadata根，再调用只读verify；不新增公开mkdir接口，也不把缺根直接当空树。非空after缺根继续拒绝。其它空业务目录/无严格meta业务目录/.rejections无有效子树拒绝。只有四类路径送strictcodec，unknown文件不忽略、不因JSON外观套codec；metadata-only“不含blob”的生产者证据属S4b，不能在S4a把所有unknown regular文件静默删掉。

每文件同一次打开raw用于hash和strict投影；目录/文件首遍签名、全名字集合、完成后stat-only二遍及root祖先重核沿accepted before设计，不二次读取不同raw作投影。S1 lookup期间其它文件变化也须二遍检出。RLock与这些检查不是抵抗任意并发恶意写者的原子快照；实际外层guard仍必需。whole-tree验证没有返回path/token，单次PASS不缓存为后续freeze权限。

## 6. 三树、delete、prepared及after冻结

### 6.1 来源和首次prepared

before来源仅固定 `workspace/portfolio/<op.ticker>`，整个树必须重新等于持久before_target_exists/before_manifest；原有 `_read_before_reference`只作查询特定ref返回record，不能为“无ref树”伪造query。应复用其低层fd读/签名/闭包与每出现record规则，新增无query全树验证，保留原查询API行为。prepared来源仅 `.dayu/repo_batches/<op>/<ticker>`。candidate来源仅operations内部metadata；不可互相回退或接受callerPath。

未冻OPEN允许一次追加一个 `NativeDeleteIntent`，旧targets/deletes及read_attempts不变；final_key规范且ticker同op，与publish final_key互斥；按UTF8稳定排序作为拟议本地规范。删项必须在exact-before的四类file inventory出现且prior_reference逐字段相等（允许null旧条目），并核其所有nonnull record位置。不允许同key替换同时登记delete，替换由新target负责。预先核publish+delete总cap。整document删除必须枚举其全部before文件，不能只记document名。

首次prepared替换只改targets_frozen false→true与prepared_manifest null→tuple；targets/deletes已经完成、原顺序不改、其它字段保持。所有target至少STAGED且本首次点只允许STAGED（更后状态在未冻domain本来非法）；无unknown dispatch；所有必要body exact验证。扫描原before及完整staging，记录prepared exactraw manifest。staging可有本次业务metadata增删改，不能要求prepared==before；但旧ref存续、删除与新target占位位置必须完整对应：旧ref未替换时同位置同ref，替换/新增target位置允许待发行null，禁止凭空贴本批尚未发行ref，遗漏target位置/额外新ref/删项不完整拒绝。before里将被删除或替换的旧非nullref同样S1验证，不能跳过。所有target位置从final_key严格推导，不由caller assignment自由选择。空targets/deletes、空prepared tuple与null严格不同。

### 6.2 全出现位置与after差异

每个strict文件均消费既有decode_file_metadata；source/rejected files[]逐name/native_history/uri及非null size/sha256/content_type核真实record；processed files字符串inventory及file_history精确同键集合，不造逐项URI/L/H/MIME。每个非null出现真实`read_record`+其历史`read_policy`，可不同policy_id但backend同；不能一个ref首次命中后忽略其它错位出现。record.final_key精确等于ticker + relative父路径 + filename；四类布局由 `_metadata_location`真实规则限定，source含filings/materials，rejected含filings/.rejections，processed为tool_snapshot_meta。source URI为record历史policy.bucket的规范s3://bucket/key。旧自然过期不算元数据损坏。

新target每个恰一assignment；assignment的path/name须等于final_key推导且kind等于intent.location_kind；reference必须是同candidate已真实S1readback的ref；不能仅domain hash匹配即放行。before/prepared/after按位置比较：保留旧ref不迁移；替换只由本批target；删除必须before存在after无该位置且delete prior一致；新增非null只能本批assignment；null可保留，绝不宣称native可读。旧A+新B不把整个ticker旧A算成新record。对target的source可见L/H/MIME非null字段核candidate，不从null补值。

prepared→after只允许目标位置native_history（或processed file_history对应项）的完整值token变为精确ref；业务字段、时间、文件inventory、路径集合与token外全部原bytes保持。删除已在prepared业务阶段完成。无patch文件要求raw完全相同；patched文件按6.3从同次真实prepared raw派生唯一expected bytes，再与candidate完整bytes比较。深度语义相等仅是补充检查，不能替代字节相等。before→prepared可有metadata-only业务变更；不可将该自由延伸到prepared→after。

首次after必须OPEN、已冻、原after=null、assignments空、所有targets RECORD_DURABLE且publication配对成立。同锁再次检查原before、staging==prepared（尚未patch）、完整candidate==updated.after、上述三树规则、所有本批record exact、全部本批target截止仍未来，然后一次CAS只写after_manifest+完整assignments。assignments排序拟采用对应targets原final_key顺序，数组唯一位置/target，重复/漏项拒；不改targets/read_attempts。第一次after冻结后不可另写/重生成，即使caller造同语义不同bytes。后继staging替换与FSswap留S4b。

### 6.3 G2：新增待审的结构 token-span patch 规范

此节是 Root 选择的**新增候选规范**，父 v8/v3 原先要求确定性来源但未打印此算法；不是既有 S3b 方法的隐含能力。仅在 journal 双文件 work unit 内增加模块私有纯helper。实际 `encode_native_file_reference(reference)`（file_metadata:108–126）返回精确三字符串对象；不另造ref encoder。S4a gate独立派生expected，S4b将来producer须调用同一受审纯规则，不各写一种序列化。

1. 输入raw来自固定staging同一次nofollow有界读取，L/H/EOF/close绑定prepared manifest。先完整 `decode_file_metadata(raw,location_kind=...)` 验UTF8、duplicate keys、有限数字、合法字符串、严格布局；不先patch坏JSON使它变合法。不使用upgrade，不接受裸caller dict。source/rejected从解码files数组中按唯一filename找准确index，processed从files inventory对应file_history精确key定位。已存在合法slot才可替换，slot原值可以null或合法旧ref，旧ref另按6.2校验。
2. 在**同一raw byte序列**上做完整JSON结构词法扫描。位置栈采用显式迭代容器栈，成员为有类型的str/int；根据真实解码后的object key和数组ordinal识别 `files[index].native_history` 或 `file_history[filename]`。string内的括号/引号/反斜线和转义均按JSON语法跳过，key用严格解码语义匹配，支持`\u006eative_history`等合法转义。不得用find/regex替换名字、UUID或null；同名业务嵌套key不命中。以byte offset保存 `[start,end)`，从值token第一个非whitespace字节到值最后字节之后，不包括外围空白/冒号/逗号。对象ref内原空白属于被替换token，可改变；其外一个字节也不改。
3. scanner支持strict codec已接受的词法：字符串全部合法escape/Unicode surrogate pair、UTF8多字节、JSON四种空白、负零/整数/指数/小数词法、true/false/null、对象/数组和任意合法业务嵌套。先验codec已拒duplicate/NaN/Infinity/非法Unicode/trailing data；scanner只确认结构并定位，不第二次把数值转float或改词法。用迭代栈不另设depth10/固定token数以省事，操作journal的depth10不适用于metadata。结构栈/扫描量受完整raw byte cap约束；codec原有解析能力/错误边界仍保持。任何scanner与codec对结构不一致为INVALID_RECORD，不回退字符串替换。
4. 每个目标恰一span，非空、边界在raw内，升序严格不重叠，无漏slot/重复assignment。replacement是`encode_native_file_reference(exact_record_ref)`结果，以UTF8 `ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False`、无尾换行编码；此值固定三键，禁止把其他metadata一起dump。可直接用受类型约束的JsonValue返回值，不用Any/cast/type-ignore；字符串token局部json.loads结果须TypeGuard精确str，不当任意业务解析器。
5. 先算输出L：累计互不重叠span长度removed≤原L，先取base=原L-removed，再逐replacement用byte_cap-base前置余量检查累加；最终L≤本文件/整树剩余min(P1,P2) metadata额度，所有计数/长度exact I64。不得按边改边加造成后续会缩短的合法最终结果被临时峰值误拒；保留输入/输出至少各一份raw的受限峰值，拼接片段总长也不得超过该额度。span数≤本文件assignment数≤operation target cap；扫描O(raw长度+replacement总长)，栈O(raw长度)，不按每个assignment重复全文件扫描。排序span后只用**原始offset一次拼接**；后面的offset不因前一个替换长度变动重算。无span返回原bytes，不统一格式化。
6. 输出再strict decode，全出现位置/URI/可选LHMIME/record、assignment和总after cap检查；核所有替换后的slot与exactref相等，token外拼接片段逐字节来自原raw。candidate从固定private根有界读取，必须len/bytes等于此expected，且完整after manifest相等。hash或语义相等而raw不同均拒。all-file稳定观察覆盖两个根，close后不保留资源进CAS；未接受输出不写after。

所有算术/解析/编码失败均在metadata发行前返回固定ABI；纯格式/容量失败且资源已成功close不额外poison，I/O/路径替换/关闭未知按§7。原metadata未知文件不进入此helper，只要求raw原样。源/候选单文件可各占一份raw，加expected输出及解析对象；峰值为有限常数倍文件cap和typed栈，不宣称只一份内存，也不整树保存正文。不要用源码“已有解析器”作此scanner正确性证明；T6增加完整词法与多span反例。

## 7. 局部状态写权限与关闭

普通CAS的结构扩展为以上delete追加、prepared冻结、after冻结，另有7.1的已提交终态窄边。READ_VERIFIED→RECORD_DURABLE仅§4入口；物理成功和METADATA_COMMITTED入口不存在于本S4a。停止动作仍OPEN→HALTED；未冻known PREPARED/STAGED且无RESERVED才可OPEN→ABORTED，沿accepted CAS。如果wire包含RESERVED/FAILED，不从JSON推导退出/重试资格；B3不被绕开。

### 7.1 G3：已提交事实上的固定残留窄 CAS

实际FS源：infra:68–75、264–272定义`.dayu/repo_batches`、`.dayu/repo_backups`、`transaction.json`；773–798用`uuid.uuid4().hex`生成BatchToken.token_id，派生staging_root=`repo_batches/<id>`、staging_ticker=`<root>/<normalized_ticker>`、backup=`repo_backups/<ticker>.bak.<id>`，journal在staging_root内。document_models:133–157只是frozen BatchToken数据字段，无native绑定检查；FsBatchingRepository:45–58只调用同core。infra:1937–1951 journal写token_id/ticker及这些路径；不能把JSON里backup_dir作为可访问路径。

本地残留集合选定三个**完整固定根**：①native `operations/<operation_id>`（包含所有body、metadata和其内部temp/未知文件）；②`.dayu/repo_batches/<operation_id>`（包含transaction.json、staging ticker及其内部任何残留）；③`.dayu/repo_backups/<ticker>.bak.<operation_id>`。必须根本身不存在，空根也算待清；不用“已知文件均没了”忽略未知后代。不扫描/删除其他batch，不查current/portfolio，不要求锁文件、共享repo_batches/repo_backups父根消失。native `<op>.json`、records、policies及必须保留的journal写入不确定证据不在可清理数据集合；native远端staging有意保留，不算未清。CAS原有journal alias/temp安全规则仍保留，不能借DONE清理或忽略不安全journal。

这些路径穷尽**当前冻结FS owner明确构造的token暂存/备份树及native固定candidate树**；不声称扫描了任意插件/未来模块。infra:391实际rmtree(...,ignore_errors=True)仅是清理尝试，不能证明absence；source里的普通S3 `_remote_journal`/remote_ops和remote delete是另一owner（infra:801–807、1010–1108），native未来分支必须按父v8分离，不能复用它然后漏掉其残留就标DONE。future native producer若创建额外临时根，必须改这份闭合集合并重新冻结评审。

**前置事实与绑定**：本入口仅接受actual journal持久MC或CP，完整expected CAS；MC只能由S4b真实FS成功专用入口写，普通CAS仍拒OPEN→MC。父v3:71/143规定native operation_id是原batch token id，真实S4b begin/commit必须检查同core实际BatchToken.token_id==operation.operation_id、ticker相同、所有token路径等于上述owner公式，且一个id不得另开batch/跨ticker复用；实际uuid4生成不等于此绑定已实现。S4a不接受BatchToken/callerPath/cleanup_ok，不把可构造dataclass或MC synthetic fixture当物理证明。MC来源guard接线尚未实现，作为明确S4b前提，不后置本地终态CAS实现。

**absence观察算法（拟新增private owner helper）**：在同次RLock、已验证P1及journalexpected下，从workspace固定fd逐级nofollow打开祖先并核同UID/真实目录，保存dev/ino/mode/mtime_ns/ctime_ns等签名及父名字绑定；native私有链仍0700，普通.dayu/repo_batches/repo_backups不机械套私有权限。三个叶名字用dir_fd、follow_symlinks=False核：只把直接FileNotFoundError视为不存在；EACCES/ELOOP/ENOTDIR/类型不符/UID不符不是absence。叶若正常目录存在，则返回“有残留”，无需遍历或读用户内容；叶若symlink或非目录则INVALID_RECORD，保留现场。不用Path.exists跟随symlink。已存在root的未知内容全部由“根存在”阻止DONE，故无需无界遍历。

可选共享父repo_batches/repo_backups整体缺失时，只能在其最近已验证祖先.dayu下确认该单级名字ENOENT，并保存该absence观察；不可把整个任意缺父路径一次异常吞为成功。workspace/.dayu/native journal链缺失是依赖损坏NOT_FOUND，不是cleanup完成。路径曾stat存在而open消失是竞态/身份不明，不能降为最初不存在。父符号链接、外部alias、跨检查inode替换、挂载/名字绑定可见漂移均拒，不能用resolved Path逃过nofollow；本地检查不证明任意外部恶意alias不存在，真实writer/fence前提保留。

检查无残留后fsync所有承载缺失名字的已打开父目录（可选父本身缺失时fsync最近存在祖先），再重查三叶/缺父、全部祖先签名与journal完整expected。这是给已观察删除补本地目录耐久门，不实际unlink/rmtree；成功close所有观察fd后才进入窄CAS末次检查/replace，整个RLock不释放。新目录出生、祖先替换或close失败不进DONE。真实S4b外层guard必须持续到journal fsync/close与return，消除本地最后检查到CAS间由合作writer造成的窗口；RLock/二遍absence不能单独证明跨进程原子性。其它ticker并发改变共享父元数据可保守冲突，不能放宽自己的叶检查。

**状态矩阵**：MC→CP要求正常“有残留”观察，只改变state；已经全部absence则该请求CONFLICT，使用MC→DONE。MC→DONE与CP→DONE要求上述完整absence+目录耐久+全部close；有残留返回CLEANUP_INCOMPLETE、保持原state，不删除也不声称未知文件归本owner可删。CP→CP/DONE→DONE为noop CONFLICT，DONE/ABORTED/HALTED不复活。所有target/readattempt/manifest/assignment不变，内部record/ref核验仍完整。readonly/poison拒写。

transaction.json若仍在必在残留根内，此入口只得出不能DONE，不消费phase、token_id或backup_dir作为成功证据；所以无需在absence门内新造FSjournal parser。若未来要根据残留内容执行cleanup或恢复swap，S4b必须对其token_id/ticker/派生路径和实际BatchToken/FS证据exact绑定后处理，未知或错绑拒绝；不能使用infra:2013–2023 generic infer-ticker/JSON任意backup路径规则。若transaction.json已删，本入口不要求重造它，依赖先前持久MC及三根absence。缺文件不变成“当初FSswap确实发生”的证明。

cleanup已完成而DONE替换前崩溃：fresh MC/CP重核absence，不重复清理；DONE replace后readback/dirclose失败：OUTCOME_UNKNOWN+poison保留证据，fresh看到MC/CP或DONE按实际分流；看到DONE不重开旧cleanup/current。目录可能被同id复用不由timeout/PID/absence排除，必须由未来S4b实际token生命周期及跨进程guard禁止。当前普通FS begin无native registry检查，这项后继义务未实现，不冒充full S4a/S4b运行接受。

资源失败：参数/合法状态冲突/min-cap且关闭全成功无需poison；开始写入、路径身份损坏、ordinary I/O、任一close未知均不可逆poison，后续写/candidate复用/dispatch全部拒。source在admission前交给本方法，不能因为还未建temp就漏close。BP2要求资源出生之前已建立try/finally和槽；stream/fd/scandir逐个关闭，首个清理失败不跳过其余；不重复close失败资源推断已释放。

沿actual `_merge_cleanup_error`：primary控制异常保留原对象；普通primary遇cleanup控制提升第一个控制原对象；其它保留primary；无primary取首错误。覆盖CancelledError/KeyboardInterrupt/SystemExit/GeneratorExit，不吞控制成NativeHistoryError。固定safe notes不泄漏key/version/path/SDKpayload。

error ABI：格式/布局/不安全文件INVALID_RECORD；caps CAPACITY；缺固定依赖NOT_FOUND（不降为absence）；stale/合法来源不等/重复位置CONFLICT；readonly/poison MIGRATION_REQUIRED；新发行deadline RETENTION_UNAVAILABLE；ordinary耐久不明OUTCOME_UNKNOWN；真实允许cleanup失败可CLEANUP_INCOMPLETE。既有typed error原样，关闭不明仍poison。写HALTED也可能失败，阻断不以HALTED持久成功为前提；不可在poison后又写HALTED伪装已记录。

## 8. bounded recovery：先状态分流，不倒推当前树

private verifier先fresh canonical/P1/全attempt重放与配对，再核journal可枚举引用。`read_operation`保持合法历史读取职责；恢复验证不偷偷对所有读取附加当前树/P2/截止门。局部分类不调用SDK、不做FS移动/cleanup、不创建新reservation；真实恢复owner由S4b后续接线。

| 状态 | 本地证据与动作边界 |
|---|---|
| OPEN未冻、无dispatch，仅PREPARED/STAGED | 按需要核body、固定原FS证据；无RESERVED/未知才允许现有ABORTED边。孤立candidate不能重造intent。不因ABORTED而删除远端。 |
| OPEN任一PUT_DISPATCHED/COPY_DISPATCHED | OUTCOME_UNKNOWN阻断；可在非poison实例尝试原CAS持久HALTED，但失败亦停止。marker落盘RPC未发与RPC成功未持久版本同分类。零HEAD/list/latest/re发。 |
| OPEN已冻、after=null | 固定staging完整等于prepared、目录闭包；target至少STAGED，STAGED仍需body，COPIED以后intent H独立无需body；READ_VERIFIED走§4，RECORD_DURABLE exactreadback。部分candidate仅在原prepared仍存在时exact补齐，不能由current重生成。无自动ABORT。 |
| OPEN已冻、after非null | 验candidate完整after，全部record/assignment；staging每路径属于prepared或after的exactL/H，路径集合不变，目录闭包。混合合法供S4b从durablecandidate补齐；其它bytes拒。不能从混合staging重新构造已丢失prepared原bytes。 |
| OPEN但staging已消失/移动 | 本地journal不能确认commit；交S4b原FS方向journal+before/backup/after完整证据。当前树单个hash/exists不足；本S4a拒开放METADATA_COMMITTED。 |
| METADATA_COMMITTED/CLEANUP_PENDING | 只核下面immutable集合；不打开current、不比较旧manifest、不补旧FS树、不RPC。body/candidate缺席合法。真实owner处理本operation残留；S4a依7.1仅观察完整absence/窄CAS，不执行删除。 |
| DONE | 同immutable核验；允许body/candidate/staging已经清理；不判FSswap，不清理current，不RPC、不查到期。 |
| ABORTED | 不重判current/旧manifest、不重新发布；内部字段/持久引用仍核；证据只能由后继owner按明确范围处理。 |
| HALTED | 保持阻止所有workspace writer，不能关闭feature逃逸；格式冲突依然错误。没有自动解除协议。 |

**终态证据集合精确限定**：从targets已有record_candidate构造ref并真实S1readback，完整比较intent/record/P1；RECORD_DURABLE必需，READ_VERIFIED在其允许历史状态不强迫尚未publishedrecord已存在。每个assignment真实readback并核对应target/final_key位置；delete_targets.prior_reference非null真实readback且record.final_key==delete final_key；read_attempts.file_reference真实S1readback并核L+1/仓库backend。缺record/policy不因终态忽略。publication双向COMPLETE仍检查。终态不核now<retain_until，不启动重GET。

v3:223明确可删除candidate；230–231明确不比较后续current。before/prepared/after只存L/H，不存原metadata正文，所以DONE没有能力再枚举那些仅在旧metadata中出现、从未进入assignment/delete/read_attempt的保留旧ref。不能调用 `_read_before_reference`冒充历史位置oracle，不以caller ref+record或hash反推位置，不把后续Bcurrent当Aafter。依Root G1候选裁定，终态只重核上述持久可枚举集合；首次prepared/after冻结仍必须完整核每个旧出现。这是时间分层，不能表述成终态重新证明未保存的raw关系；不新增archive/receipt/wire，不把candidate清理当数据损坏。该解释随本v2接受独立审查。


OPEN after已冻的mixed staging中，原prepared的某些raw已合法被after替换。恢复只核持久prepared/after manifest对每文件的二择一与完整aftercandidate、内部assignment/records，不能再次要求全部prepared原raw同时仍存在；原三树全差异证明发生于首次after门。before原树已经swap时也不可套exact-before oracle。FSswap识别仍按v3:169/S4b实际FSjournal，不由本private verifier猜当前状态。

## 9. 故障窗口、实现顺序与验收证据

同一work unit顺序：①在actual accepted预算freshfreeze上确认无签名/所有权漂移，抽取必要private稳定扫描/纯位置验证，保留旧oracle契约；②record+advance；③metadata文件/整树；④delete/prepared/after完整转移；⑤局部recovery/终态校验及7.1允许cleanup状态窄CAS；⑥完整回归、单次最终freeze、A/B/Root。不是六次微计划/六个独立authority。本v2的G2纯span helper和G3 absence门均限双文件；若实际实现需额外生产依赖或无法满足严格codec词法/固定路径闭合，报告具体冲突重新冻结，不临场改schema或退回semantic-only。

- T1：P1合法OPEN/DONE在P2更紧仍只读；历史不同policy同backend合法；缺/错policy/hash/record失败；最大合法canonical/nodes/caps，bool/溢出/null-vs-empty；不以旧inventory冒充测试。
- T2：旧CAS全部正反例保持；z→a排序、一个delete、target/delete互斥、全document删除遗漏、prior null/non-null；prepared首次原子冻、target未STAGED/未知marker/无body/extra集合拒；重复/跨级/任意attempt mutation仍拒。
- T3：唯一COMPLETE匹配READ_VERIFIED正例，缺/错target/错L/双COMPLETE/COPIED孤立COMPLETE零record写；S1同candidate重复create、record先耐久再崩溃fresh重入、冲突record；首deadline到期零publish，第二deadline到期record保留journal不进；P1 owner不可误P2；S1 existing dir fsync失败不成功。
- T4：source所有admission失败仍close；L0/短长/错误H/非bytes/oversize read/EOF/close、shortwrite0、temp碰撞、final幂等exact/冲突、symlink/hardlink/父替换/0600及0700、ordinaryportfolio合法0755；完整unknown文件计入、额外空业务目录拒、合法固定空根、上限±1；同raw hash+decode、lookup时另文件变动、stat-only二遍。
- T5：四布局全部，source/rejected URI/bucket/key/可选非nullLHMIME错误；processed合法仅inventory+history无伪字段；每次旧ref出现错位，即使查询目标先正确也拒。before缺失/后来current不等、staging错hash、candidate缺项多项、无固定owner候选拒。
- T6：旧A+新B、metadata-only、删除/替换/整document、null旧项；target恰一assignment、跨doc/类别/filename/错record、伪新ref拒；prepared→after夹带时间/业务变更拒，非patch文件raw改变拒；全部targetdeadline；after+assignments一次替换，不能prefix冻结。
- T6b：G2 byte oracle正反例：pretty/compact、CRLF与尾空白、key乱序、字符串中假native_history/括号/引号、转义key及Unicode surrogate pair、UTF8多字节、-0/1e+2/小数、不相关深嵌套、processed转义filename、多target同文件变长/变短的多span。span外byte-for-byte不变；错index/错层级/重复span/重叠/span越界/缺slot/新key/非ref字段改动/候选语义等但空白不同拒；最大合法codec深度不加depth10，L增长恰cap与超1；无assignment raw原样。
- T7：每恢复行合法wire正反例；marker在RPC前/后相同HALT；STAGED缺body失败而COPIED与终态允许；after混合prepared/after合法、第三值/额外路径拒；DONE清理candidate后current被B修改或删除仍核内部record成功，缺record失败且零current访问；恢复不会补写旧metadata或自动GET。
- T7b：G3 MC/CP三根全不存在正例及任一空根/未知后代/transaction残留阻DONE；MC有残留→CP；叶symlink/文件/错UID、祖先symlink/缺必需父/可选父稳定缺席、stat后消失/替换/重现；fsync/close失败和跨检查创建拒；response丢失fresh重核。transaction错token/path不被读取为成功证据；sameid复用和普通remote_ops隔离是S4b接线必测，CPU synthetic MC不证明绑定。DONE后Bcurrent变化仍零current访问。
- T8：真实temp出生前后、read/write/fsync/fileclose、link/replace前后、finalreadback、dirfsync/close、所有source/scandir/ancestor关闭；每窗核磁盘旧/新可能状态、poison、证据保留、无返回成功及无续行。S1成功journal失败、after成功响应丢失、cleanup成功DONE写失败分别freshread而不猜。四种control×ordinary/control多重cleanup，identity与继续关闭。不能用只mock顶层“成功”替代真实本地文件窗口。
- T9：新freeze精确两Python路径Black/Ruff/Pyright全0，完整测试模块fresh CPU在umask022/077均通过；coverage覆盖**整个journal** statement+branch合计≥80%，excluded=0，不能只报新增helper或高命中用例。保留rawcommands/stdout/exit/coveragejson、源pins、freeze、最终文件SHA；A/B独立code review及Root各H/M/L=0/0/0才可能接受local completion。测试合成remote状态必须标synthetic，不当S4b集成通过。

验证后Root另核旧31+新增3源pins及v2衔接pins、requiredabsences、index/dirty保护及实际新finaldisk；本轮不读HEAD/index，freeze中的HEAD/status仅原授权记录，未宣称自行现场验证。没有commit/push/PR或feature启用授权。

## 10. 已整合候选决策、条件与后继完整目标

G1采用时间分层：首次全出现核验，终态持久可枚举内部绑定；没有重建已删raw的承诺。G2采用6.3新规范，S4a独立原raw span派生与candidate逐字节比，S4b producer遵循同规则。G3采用7.1 MC/CP上三根absence窄CAS，保留S4a MC→CP/DONE、CP→DONE，不永久后置或靠caller标量；实际cleanup仍归真实FS owner。

当前源码可证明固定路径和普通BatchToken生成公式，不能证明**尚不存在的native MC生产者**已完成同token绑定、token不复用、generic cleanup排除native、实际guard连续持有及没有另造remote_ops。这些是G3的明确运行前提，保持OPEN的S4b接线义务，不是本地absence helper的可伪造参数。7.1局部实现可以在合法synthetic历史状态上测试，不以测试把这些前提标closed。若未来native分支新增额外临时路径，现三根闭合必须重新审查；不得将本稿误读为任意FS实现的穷尽证明。

S4b仍承担真实WriterLease.native_operation和schema SH→recovery→ticker→native guard、跨进程单writer、budget真实ownerexit后新ordinal、publication S2原bytes与COMPLETE+READ_VERIFIED一次写、typedFAILED实际body字节+全close、P1/P2配置及各deadline、按6.3确定性patch/staging替换/FSswap和实际cleanup、ordinary/explicit历史GET不依赖current且不改DONE。actual预算代码独立接受及fresh final disk冻结仍是未来本地coder依赖，本稿没有读取或改动它。

S4c保留SEC/CN/HK/rejected/rescue/startup、generic cleanup先排除native IDs、HALTED禁止普通mode接管；S5保留真实隔离MinIO/aggregate。原十shape来源与3212→3215业务来源任务完全不被本地Fins测试覆盖。研究→提案→模拟成交→账本/结算→同账本收益风险成本→人工决策仍未验收。

本稿及Root候选裁定都待独立双审，父v8/v3未修改。没有self-acceptance、代码实施、fullS4a或业务验收声明；交付完整回读后停笔。
