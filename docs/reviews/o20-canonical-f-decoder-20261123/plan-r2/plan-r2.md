# O20 canonical F 纯解析及候选投影实施计划 R2

**供独立 rereview；仅修 M-O20-F-PLAN-01/02，不是实施、运行或来源验收。** 窄修GO d547611f83cfb844765a3a4ed55b500eb54b978397b8dba7ab2ebca955ead8a3，完整原review c9387bbdee166827fd6fa6c6d4909c292a3e549888c3cea33d264d41d3f30fdf。原R1/inputs/review不编辑，只新plan-r2.md、actual-inputs-r2.json、fix-r2.md。 本单只补整个业务目标所必需的 pure decoder，不把组件接受当完整 S1/S2。授权 f7351bfb85bb3598390287d8d11db57204d003e981bfd53c889e664471d48f8a；六个原纯 codec 内部入口命名演进另依 74832d9a5a19435804fe8cc1e30030b111ea3316b01dcbd017d65c6365072ad8。原冻结 B1/23 源及其物理 seal 不动；未来由 Root 另建 O16-O20-Canonical-F-Decoder-worktree-20261123，从已接受 S0b commit19ce80b5a54b8054c483b57830df96cf85c5bf42 隔离。本文不创建该树、不操作 index、不提交。

## 1. 实际基线及动机

当前只读基线是 O16-O20-Independent-F-S0b-worktree-20261122，HEAD19ce80b5a54b8054c483b57830df96cf85c5bf42，tree778312f051b8270eaf2e13d0b2f408296344ccd4，working/index clean。R1时原source23已两独立NOFOLLOW FD全读并匹配，172输入与128模块保守AST闭包保存在actual-inputs-r1.json（SHA bdf74d0e7244a8ad421e48c795edad31a9438b02dd3490e8de1750b7177508fd）。R2只重读本轮GO/报告/R1两件/上游两控制及三份时间源码，共9实际输入；三源码与R1记录fullstat9/flags/bytes/SHA全相等，不声称重采172项。当前HEAD/tree/status以GIT_OPTIONAL_LOCKS=0只读核。精确新记录见actual-inputs-r2.json（32b635f57f99bd5b471da52b6d876fff7d3ddf1ef7e58593ff956551def7a21c）；无源码执行或import。

依据是已接受 canonical R1 proposal553026f30720ab81c450b84a60eb52b380f1c7891e9e95a3f8fa2055f6d86b62、采纳 e7d0a827535211c856e21da4a50f3d3f3349f3bef98447852654357061ee7564、复审 d3c4ab57cfdc393ab366e4c345d34d56271bcbf540dda86746c14db4812889c5；R0只补未被 R1 改掉的原八块 wire 表。source discovery736e7b7504d4df79aec594e570a9632b4f926686e307524542a5ebc37b7ab85e 指出整包 decoder 尚无，原 request/A0/leaf codec 已有。S0a framing/origin 与 S0b 候选文件算法已接受，却不解析整 F，也不认证来源。故补有限 parser 是必要工作，不新做 F0 编码、签名、数据库或来源假体。

目标：从一份不可信 exact bytes，界内读取已有八块，复用原 codec 检查字节结构和可从 F 自身判断的关系，保留原始 bytes，输出明确 candidate 与原12字段候选投影。不接 expected_host/retained/PG proof/path、回调、授权 bool、Host owner/FD 或网络对象。没有 Qualified/Verified/Authenticated success 标志、token、permit 或可携带资格。对完整可信来源的缺口不会通过 DTO 构造消失。

## 2. 有限文件及两个顺序切片

### A：原 codec 六入口内部命名，先接受后接 B

**A前置证据资产**：先物化未来隔离树workspace/tmp/o20-canonical-f-decoder-20261123/validation_controller.py与test_validation_controller.py，二者属于A而非B。首个baseline tool前已保存完整来源并冻结实际源码/全stat9+flags+SHA/config/命令manifest，自身strict/coverage无豁免。baseline阶段尚未改名，也无新codec-access test/B模块，集合7件；A-final加入codec-access test为8件。精确阶段合同见§9，不增框架或自授B权限。

仅在未来隔离树改以下五个既有文件：

1. dayu/host/host_store_v3_operation_contracts.py：六定义及其内部引用改名，原算法/编码/域/异常不变。
2. dayu/packaging/host_store_v3/runtime_broker_handlers.py：对应 import、注解、调用及准确源码嵌入文本引用改名；writer/owner/capture/history 正文语义不变。
3. tests/application/test_host_store_v3_first_send_intent_owner.py。
4. tests/application/test_host_store_v3_send_intent_commit_capture.py，含小进程 script 字符串内引用。
5. tests/application/test_host_store_v3_first_send_intent_projection.py。

|原名|新内部跨模块可调用名|
|---|---|
|_HostStoreFirstSendIntentRequestV1|HostStoreFirstSendIntentRequestV1|
|_encode_host_store_first_send_intent_request_v1|encode_host_store_first_send_intent_request_v1|
|_decode_host_store_first_send_intent_request_v1|decode_host_store_first_send_intent_request_v1|
|_first_send_request_wire_v1|first_send_request_wire_v1|
|_runtime_slot_request_wire_v1|runtime_slot_request_wire_v1|
|_runtime_slot_result_wire_v1|runtime_slot_result_wire_v1|

这是内部原合同访问，不改 package __init__/__all__，不添加旧名 alias、转发 wrapper、公共 facade、动态 file loader、sys.modules 替身或新通用 CBOR reader。全仓精确符号引用清查发现当前仅此五文件；实施时须复核，如果有额外实际 caller，先报告 Root，不漏改或擅自扩范围。既有 application tests 只做对应改名，不改断言、fixture 或准入保护。新增 tests/application/test_host_store_o20_f_codec_access.py：纯内存构造原类型、原请求/结果向量及坏输入回归，不 import 原 owner/capture 测试装配，不调用 handlers 私有 writer/helper。原 request/leaf bytes 期望独立字面量或既有 accepted 向量，不从待测 decoder 生成期望。

全五文件做双向映射归一 AST 全等及 diff 审查；检查 annotation、import、attribute、字符串内脚本和旧名字无残留。body 内仅符号替换允许，literal bytes/domain/error/DDL/SQL 必须保持。嵌入脚本先原字符串解析 AST，再同名归一比较；不能只比较外层 AST 常量而漏字符串内改动。A 独立源码审查及真实适当 strict/纯 codec 检查通过后，Root 才可准许 B；不把 A 接受当来源或 Host 运行许可。

### B：单一用途 decoder

B只新增dayu/services/internal/o20_canonical_f_decoder.py与tests/services/test_o20_canonical_f_decoder.py；A的controller/test已前置，不在B首次创建或发明。A-final8件加D/DT为B-final10件；必要通过后更新tests/README.md当前可用命令。禁止 socket/CLI 服务、root opener、S0b store 装配、B1 调用、捕获/历史调用、数据库/文件 IO、Host 生命周期、包导出或投资 storage 反向引用。Host 不 import Service。

证据 controller 复用当前 canonical s0b_validation_controller.py 的已审 e9 execute/首错 carrier/命令上下文/新件持久原语，以及 focused_runner_r4.py 的显式枚举和独立尽力收尾规则；只适配本单固定源码、输出、命令、指标，不能退回旧 2e63 wait 异常实现，也不复制旧47测试命令或旧 W/WORK。实际所用所有证据工具源码均冻结并纳 strict。保持这些原语的归一 AST 对应，变化处逐项解释，不建新通用框架；最终执行入口为新 controller 自身，不能由旧 driver wrapper/reexport 隐藏来源。

## 3. 原模块复用及 import 边界

Service 可以向 Host 纯合同单向依赖，不能 Host→Service。ordinary import 原 dayu.host.host_store_v3_operation_contracts，原 dayu.packaging.host_store_v3.receipt_archive，原 dayu.contracts.agent_execution；不复制编码器、不从源码字符串 exec、不替造 __file__/sys.modules。Service-private parser 的测试直接通过 dayu/services/internal 的 PYTHONPATH 普通导入模块，不触发 dayu/services/__init__.py 的 Service 装配；这沿用 S0a 已有测试边界，不在产品增加 import bypass。

实际文本/AST结论：dayu/__init__.py、packaging 两层 init、services/internal init 不装配；contracts init 为按需导出。host init 急切导入 Host/Executor/startup_preparation，进而 engine init 导入工具定义。保守本地闭包128模块是 AST 条件分支并集，**不是已执行的 runtime module 数**。检查到的初始化包括 dataclass/regex/常量、默认配置值、内存 Lock、默认内存 ModelCircuitBreakerRegistry；其 state_path 缺省为空，SQLite 分支只有显式非空时构造。quiescence 顶层 build_host_store_official_legacy_admission_request_v1 只构造固定请求值；_PosixFilesystemLimits 无自定义构造 IO。dayu.log:33 注册日志级别；web_playwright_backend:272 注册 atexit 清理，初始 browser/instance 为 None，未在注册时启动浏览器。Windows 专用 ctypes.WinDLL 是平台分支；没有据其导入声称 Linux/Host 资格。未发现这里直接启动 Host、打开 DB 或发网络的顶层调用；不能把导入类等同实际启动。

但外部 aiohttp/requests/pandas 等包初始化本轮未执行/未认证，静态闭包不能替代未来验证。ordinary-import guard按阶段固定：A-baseline/A-final仅原Host请求合同、receipt_archive、agent_execution及真实依赖（baseline旧名字、A-final改名后）；A不得物化/查找/预加载/导入B decoder/test或用dummy/callback替代。B获Root另准且D/DT实际物化冻结后，B-final才加本次真实candidate，核真实__file__/SHA。stage枚举只选择验证目标不授实施门。每次先标准库audit/trap，再该阶段普通import；禁止 sqlite3.connect、subprocess.Popen、socket connect/send、文件写/创建/删除/rename 等应用 IO；允许 Python 正常只读加载已 pin 的源码/依赖，禁 .env/credential 读取。记录实际解释器/argv/PID/已加载模块真实 __file__ 与 SHA，证明命中本次隔离树原 codec；同时原静态顶层检查防 Host/Service 构造或 register 启动调用。守卫只在测试进程，无生产 callback/auth seam。日志级别注册/内存锁/atexit None 清理如实记录，不称无一切副作用。若发现实质 IO/启动、导入失败或必须变更其它来源，STOP 向 Root 给精确证据；不自动提取中立层、不放宽守卫、不安装依赖凑绿。本轮没有执行此 probe。

原 codec：HostStoreReceiptArchiveSerializerV1.decode_receipt/encode_receipt 验原完整103键 Body、canonical wrapper 与 Body 域哈希；调用前另执行 F 的131072 wrapper/32768 request/65536 result限，不能继承 serializer 为其它操作容许的大 cancel result。原 NO_IO request decode/encode 与新名 runtime_slot_request_wire_v1 重核 bytes/requestH/semanticH。SEND 用新名 decode/encode/first_send_request_wire_v1。**不新增 NO_IO result decoder**：取已原 codec 验过的 NO_IO Body committed_at_utc_us，调用原 runtime_slot_result_wire_v1(no_io_request,utc)，对原结果 bytes/hash；由原函数完成旧7键 map 编码，Service 不复制 schema/CBOR reader。SEND result/physical leaf 用原 parse/encode_receipt_entry_v1、parse/encode/hash_run_provider_receipt_v1、parse/encode/hash_usage_observation_v1、provider_operation_identity_sha256_v1；只在 F 本层计算 accepted op/version/result 域关系，原 domain literal逐字对原来源固定，不改 F0 编码。

## 4. exact wire、类型及前置边界

只收 type(raw) is bytes；拒 bytearray/memoryview/str/None，不提供自定义 buffer 或隐式转码。入口任何切片前校1..271796。游标仅解析本层大端固定字段；每次 take 先检剩余长度，长度先比较本字段上界与剩余 bytes，再切片/调用原 parser，不按声明长度申请 buffer。不支持 padding、NULL、未知版本、附加 frame、尾字节、容错、截断修复或 JSON 转码。

UUID 以原网络序16B恢复 exact UUID；route installation/ledger/admission/invocation 非零依现存 B1约束，不额外要求 UUIDv4/变体。authority UUID按原类型合同，不凭本单臆加旧 codec 不要求的限制。文本只原 strict UTF-8（长度是bytes），不 trim/normalize/替换；run 接原 run_[0-9a-f]{32} 规则及 authority 验证。所有 H 由wire原32B保存，不混 hex ASCII；投影时才 lowerhex64。所有 Python int 无损，bool不冒int；wire u64不等于自动合法业务整数。

|顺序|准确字段顺序与本层界|最大B|
|---|---|---:|
|1域|ASCII DAYU_O20_STAGED_HOST_SEND_V1 + 单NUL，逐字比较|29|
|2 route|installation/ledger/admission/invocation UUID各16；actual_database_oid、relay_oid各u32（1..2^32−1）；invocation_version u64正signed i64；intentH32|112|
|3 scope|scopeH、slotH、database_observationH、catalogH、activation_M各32；fence_device/inode u64（现B1 dev≥0、inode>0，均≤signed i64 max）；schema_user_version u32（现B1正signed integer）；bitmap u8恰3|181|
|4 definition|u8 count恰3；每条 segment_id u64、ordinal u64、receiptH32、op u8、post_M32。segment/ordinal正signed i64；op恰1 INIT、2 REWRITE、3 STRIP；三种各一次，INIT在先，ordinal递增；变换实际顺序不由枚举值排序|244|
|5 authority|tenant/job/correlation UUID；run u16len+1..256原UTF8；original_attempt/send_id UUID；send_fence/issued/expiry/start各u64；sink/binding/authority_fingerprint各H。fence正signed i64；issued/expiry依原0..253402300799999999及expiry>issued；start恰0|466|
|6 fingerprint|SEND inner provider_request_fingerprint H32，独立于authority_fingerprint|32|
|7 两A0|先NO_IO后SEND；各 ordinal u64、post_writer_epoch u64、receipt/request/result/post_business_root/post_M各32；u32 wrapperlen+1..131072原wrapper。两 ordinal/epoch正signed i64；原request1..32768/result1..65536|262504|
|8 leaf|u32 leaflen+1..8192原physicalbytes；leafH32；结束后必须EOF|8228|

和为29+112+181+244+466+32+262504+8228=271796。authority run实际固定格式远小于256、各codec约束可更窄，故这是相加安全上界，**不声称存在各块同时最大且业务合法的正例**。u16/u32/u64只描述线宽，业务更窄界来自上表原合同；route/physical scalar的形状合法不证明登记/物理真实。SHA32任意32B结构可接受；全零 opaque H不自动被当真实，也不发明原合同之外的“必须非零摘要”规则。

## 5. private typed API 与数据结构

唯一业务调用入口：decode_canonical_f_candidate_v1(raw:bytes)→CanonicalFCandidateV1。无整F生产 encoder（测试可有独立assembler），无service/transport/put/load入口，也无可由caller选择的hash、limit、codec或validator参数。投影在完整解析/关系检查后同次生成，不对任意外部DTO跳过检查单独发 projection success。

所有类型为本内部模块的 frozen slots dataclass，摘要/byte字段 repr=False；完整中文参数/返回/异常文档，无 Any/object/cast/ignore、getattr 动态取字段、开放 dict 或胶水回调：

- CandidateRouteV1：installation_id/ledger_id/admission_id/invocation_id:UUID；actual_database_oid/relay_oid/invocation_version:int；intent_sha256:bytes。
- CandidateScopeV1：scope_sha256/slot_sha256/database_observation_sha256/catalog_sha256/activation_manifest_sha256:bytes；fence_device/fence_inode/schema_user_version/transform_bitmap:int。
- CandidateDefinerV1：segment_id/ordinal:int；receipt_sha256/post_M:bytes；operation:Literal[1,2,3]。definition固定 tuple[CandidateDefinerV1,CandidateDefinerV1,CandidateDefinerV1]。
- CandidateA0V1：ordinal/post_writer_epoch:int；receipt_sha256/request_sha256/result_sha256/post_business_root_sha256/post_M:bytes；raw_wrapper:bytes；receipt:原 HostStoreOperationReceiptV1。内部具名取值必须用明确 type(... ) is int/bytes/str 做 union narrowing，原 fields 的 key用本层具名常量按已pin的0..102表定位；不 import archive._Key私有枚举或复制CBOR schema。wrapper中的request/result原bytes通过已校验 fields 保留，无新JSON容器。
- StableHostProjectionCandidateV1：恰下节12字段，无额外verified/permission/状态旗标。
- CanonicalFCandidateV1：raw_bytes:bytes、transport_bytes_sha256:str；route/scope；definition固定三元组；authority:原ProviderObservationAuthorityV1；provider_request_fingerprint:bytes；no_io/send:CandidateA0V1；first_leaf_bytes:bytes、first_leaf_sha256:str；stable_host_projection:StableHostProjectionCandidateV1。所有原bytes保留，不规范化替换。构造这个内部值从来不认证来源；调用者手工构造candidate也不获得下游资格。

错误为 CanonicalFCandidateDecodeError(ValueError)，code:CanonicalFErrorCode枚举、block:Literal[envelope,route,scope,definition,authority,fingerprint,no_io,send,leaf,projection]、offset:int（0..len(raw)，不可取得则0），不含任意输入文本/路径/F内容。封闭code：INPUT_TYPE、CAP、TRUNCATED、DOMAIN、TRAILING、FIELD、DEFINITION、AUTHORITY、A0_SCHEMA、A0_RELATION、REQUEST、RESULT、LEAF、RELATION。先总类型/容量→按8块wire读取→NO_IO/SEND原codec→跨块关系→leaf→投影；同一坏字节多重失配取此固定顺序首个失败。原codec的ValueError/原schemaerror在对应边界通过显式 cause保留；MemoryError/系统异常不伪装为候选格式成功/继续尝试。无silent fallback/修复/宽松重试，失败返回零candidate。

## 6. 全部可判定关系及不可判定边界

1. definition三op恰一次、INIT在先、ordinal严格增加且最后definition.ordinal<NO_IO.ordinal<SEND.ordinal；segment_id按历史方向不后退，最后post_M==scope.activation_M。不强制op2在op3前，不用枚举重排。没有三个原definer wrapper，所以其receiptH、scope/slot/catalog/database observation、M变换真实性不在本层自证；它们由G2实际安装/closure核验。
2. 原archive decoder核两wrapper规范性、所有103键/分支及Body域SHA，另 encode_receipt(decoded)==raw。F头ordinal/postepoch/receiptH/requestH/resultH/postbusinessroot/postM分别等于各Body对应值，receiptH取receipt.receipt_sha256原Body域，绝不取sha256(wrapper)。原Body已要求post_epoch==globalordinal==pre_epoch+1；两op分别OUTCOME_RUNTIME_SLOT_RESERVE_V1与OUTCOME_PROVIDER_RECEIPT_APPEND_V1，version1、class MUTATION、result APPLIED；原transform/cleanup/run-cancel扩展区key17到PRIOR_BOOT_ID前均为None（PRIOR_BOOT_ID实际key按原表，不把它本身清空）。两postM==scopeM。
3. NO_IO request经原decoder/reencode/wire，比原 request bytes、requestH与semantic key；SEND同理。两request.authority==F authority13（全部13逐项、exact类型），两种原request自身构造器完成原identity/sink以及authority时间/形状验证。SEND innerfingerprint==F fingerprint；SEND.request.no_io_receipt_ordinal/hash==选中NO_IO的globalordinal/Bodyhash。不能混segment内ordinal或最新W19；NO_IO/SEND不要求相邻，允许合法其它操作穿插。
4. 原receipt Body中的NO_IO committedUTC用原runtime_slot_result_wire_v1重算原result bytes/hash。SEND result先原parse_receipt_entry_v1且原encode完全等raw；用原operation/version1与原结果域DAYU_HOST_STORE_CANONICAL_RESULT_V1单NUL、u32 op字节长+opASCII、u32 version、u32 result字节长+raw，重算SEND resultH。不从JSON普通dumps、裸sha或新CBOR重造。原NO_IO semantic domain DAYU_HOST_RUNTIME_SLOT_KEY_V1与SEND DAYU_HOST_SEND_INTENT_KEY_V1由原wire函数计算；不是F transport SHA。
5. 固定内在关系为 **authority.issued≤NO_IO.committedUTC≤SEND.committedUTC<authority.expiry**，保原Body committedUTC的1..253402300799999999、authority原scalar界/expiry>issued/start=0。issued是authority[7]、expiry是authority[8]，不采当前Clock/lease。原handlers:3713–3738明确issued≤now<expiry，:3831–3870同一sample.utc_us用于业务行/结果/Body；原request构造器不接committed，原resultwire只查UTC范围，不能假定它们已验下界。

   原A0 schema/摘要、request/result canonical重算及authority13相等先核；随后依次(i) issued≤NO_IO，失败RELATION/no_io/offset=NO_IO外层A0起始；(ii) NO_IO≤SEND，失败RELATION/send/offset=SEND外层A0起始；(iii) SEND<expiry，同为RELATION/send/SEND起始；然后leaf关系及投影。原scalar/codec更早错仍先按FIELD/A0_SCHEMA/AUTHORITY报，多关系同时坏取(i)→(ii)→(iii)首错；只比F内整数不授来源/Clock资格。

   SEND原ReceiptEntry.lifecycle_ordinal=0、request_fingerprint==F innerfingerprint.hex；provider_operation_identity_state=NOT_OBSERVED，identity SHA经原provider_operation_identity_sha256_v1(NOT_OBSERVED,None)相等。leaf为SEND_INTENT、request_ordinal0、run==authority.run，route/model/account各nullableH与SEND原request相等，provider_request_id=None，occurredUTC==SEND Body committedUTC。usage由原parse/encode/hash验证schema1、NOT_OBSERVED且八计数全None；不能把合法不同用量状态放行。
6. 原physical leaf bytes经原parse_run_provider_receipt_v1；原encode必须完全等输入，其值等于SEND Entry.receipt，Entry的leaf SHA和F leafH均等原hash_run_provider_receipt_v1；原leaf域是ASCII dayu.agent.provider-receipt/v1单NUL+原bytes，不是裸sha。ReceiptEntry.receipt经原encode也必须等同物理leaf原bytes，拒语义等但字节不同。
7. 原A0 Body中segment/segment内序号须保持原合法界；SEND.segment不得早于NO_IO.segment；同segment其段内ordinal递增。两原globalordinal若相邻，SEND.prior_receipt_sha256必须等NO_IO.Bodyhash、SEND.pre_business_root等NO_IO.post_business_root；不相邻时不能假装NO_IO是直接前驱或用两wrapper代完整祖先。原两postroot和更早definition.receiptH之间的业务/物理链、全部intervening receipt、floor/head/BEGIN/PREPARE/FINALIZE/安装记录留G2。解析器不根据opaque值自行“补祖先”。
8. route.invocation/installation/ledger/admission与真实Job/B1/原authenticated delivery匹配、同scope真实FD/DB/bitmap/M、历史当时admission floor、原lease/登录与时钟、真实physical runs/escrow/leaf列、业务root重建均无法由F自身证明。不能为了满足“全关系”调用 handlers owner、当前stat、DB或历史capture。对这些明确只保字段，不返回来源结论。

一致重写opaque root/M/登记身份并重新用原codec形成内部一致bytes，可能仍被本层接受为candidate；这正是纯解析边界，必须有对应测试，不能把它包装成“篡改也认证通过”。scope/DB/fence改变而91B前像没变时writer摘要不变是既有合同，不是容许跳过下游原F/独立origin比较。

## 7. 91B与恰12字段投影

一次SHA256：ASCII DAYU_O20_WRITER_BINDING_V1单NUL共27B || route.ledger_id.bytes16 || route.admission_id.bytes16 || scope.scope_sha256原32，恰91B→小写hex64。不用scope-only旧式、最新writer、安装ID、wrapper裸SHA、hex ASCII、带连字符UUID文本或双重hash。

|字段/类型|唯一已解析候选输入|
|---|---|
|writer_binding_sha256:str|上式91B|
|operation_receipt_ordinal:int|SEND globalordinal正signed i64|
|operation_receipt_sha256:str|SEND receipt Body域H→lowerhex|
|request_sha256:str|SEND原request域H→lowerhex|
|result_sha256:str|SEND原result域H→lowerhex|
|writer_epoch:int|SEND postepoch，已等globalordinal|
|post_root_sha256:str|SEND postbusinessroot，非postM/chainhead|
|request_ordinal:int|原physical leaf0|
|lifecycle_ordinal:int|原SEND Entry0|
|provider_request_fingerprint:str|原SEND inner H→lowerhex，非authority fingerprint|
|send_intent_receipt_bytes:bytes|原physical leaf bytes|
|send_intent_receipt_sha256:str|原leaf域H→lowerhex|

字段集合、顺序、类型与原ConsumedSendIntentHostCaptureV1投影一致，但本单不 import/构造投资storage的“真实Host capture”接口，不调用原consume verifier/PG。既有mapping-vectors含writer9fa44ee08054256aa8d8777ab5e8273303e70e9098f3900fefe6f13b3ef082cd及三个singlebit预期，复核独立91B helper的投影子算法；其中8b*32 Bodyhash是opaque synthetic占位，**不能直接冒充整F parser正例**。完整正例必须用原Body/原codec构造完整一致synthetic A0/leaf，再独立按上表期待12值。

## 8. 必要且有限的 synthetic 验证

未来实施GO才可执行。固定测试矩阵以分组+参数清单冻结实际caseids与JUnit实数，不在本计划编造尚未运行的测试数或PASS。不得运行真实Host/SQLite/peer/Clock/VM/服务，原3491/444/47/68不重跑。

|组|直接目标和负例|
|---|---|
|A原codec回归|原415B SEND request/原NO_IO request、canonical result、域H及semanticH独立bytes向量；新旧命名映射归一相同。原错误CBOR键/重复/乱序/非最短/NULL/错type/尾随；NO_IO错createdUTC/result bytes/hash拒，无新resultdecoder。检查六旧名定义/引用皆消失、五文件无行为差异；纯测试不得import原capture fixtures|
|B总包/游标|exact bytes类型拒；0/1/271796/271797界；正确域/单NUL/缺NUL/改字节/多NUL/尾随；合法整包每个offset全部截断（参数可单测试循环明确计切片数），尤其全部长度字段内/边界；u16/u32巨大声明、0、cap±1及remaining±1，确认先限长再原decoder、无依据声明大分配|
|C标量与结构|route四UUID截断/零值；网络序单bit产生不同合法值而非虚称所有异UUID都可无外部期望拒；OID0/2^32边、version0/I64max/max+1；设备0/inode0/越界/schema0/超signedinteger/bitmap非3；definition count2/4、错/重op、重复/逆ordinal/后于NO_IO；保持合法两种transform顺序，不自造2先3；run0/256/257、非法UTF8/NFC/原run格式；authority fence/time/start/sink/十三字段关系逐项破坏|
|D原A0与域|每wrapper/request/result cap±1及body规范/103键/原分支；头与Body每项错ordinal/epoch/receiptH/requestH/resultH/root/M；错op/version/class/APPLIED、扩展字段非None；wrapper裸SHA替receipt Bodyhash、错domain/u64长/包装域；用原seal重新算Bodyhash后仍保错request/result的负例，防只验外层摘要|
|E跨块|F/两request的每一authority13不等；innerfp误用issuerfp；NO_IO ordinal/hash指错A0；同segment序号逆序；SEND≤NO_IO；相邻priorhash/pre-root不等；**合法interleaved ordinal通过candidate**，不拿两A0替完整closure；issued≤NO_IO≤SEND<expiry内在关系，用下表原codec重封的完整向量归因|
|F结果/叶|Entry lifecycle非0、leaf request非0、状态/identity/usage非NOT_OBSERVED、usage计数不None、错误run/route/model/account/time/providerid；叶原domainhash/Entryhash/Fhash/规范bytes逐处改；语义同但非canonicalJSON/额外键/重复键/非法编码/尾随/超8192；leaf与Entry相异；结果hash改版本/op/长度原域拒|
|G投影与边界|全部12逐项独立期待；91B已接受向量+scope/ledger/admission singlebit；scope-only旧公式拒测试；同改opaque元数据及全部关联hash可仍candidate，无authflag、无FS/Host/PG动作。非同源route/历史floor缺失不会伪造verified结果；不修改原S0b UNKNOWN/实际来源语义|
|H导入/证据收尾|独立ordinary-import trap及真实__file__/SHA；新controller真实入口synthetic短child/固定mock命令：first-success后second launchfail/knownfail/waitUNKNOWN/terminalIO失败；同Popen异常后最多一次1.0s boundedharvest，原首错object/context不被secondary或前成功PID覆盖；两rawFD独立close；UNKNOWN不fchmod/fsync/readbackseal/parse活流，后续test-owner release/wait另记不回填；scandir open/next/entry/iteratorclose/FDclose出错completefalse，余sibling与terminal尽力；无首错时真实IO成为首错且不借前成功toolctx|


### M01完整原codec重封向量（仅B另获准后）

统一合法authority issued=200、expiry=300，原Unix微秒整数，无实时采样；其余全部完整内部一致，不在旧包改时间后留下坏hash。

|固定case id|NO_IO committedUTC|SEND committedUTC|真实decoder期待|
|---|---:|---:|---|
|time-issued-minus-one|199|201|RELATION/no_io，下界|
|time-issued-equality|200|201|完整candidate/12投影，允许等号|
|time-expiry-equality|200|300|RELATION/send，严格上界|
|time-noio-after-send|201|200|RELATION/send，错序|

每case用原NO_IO request/wire及runtime_slot_result_wire_v1(request,NO_IO_UTC)生成canonical请求/结果/摘要，更新NO_IO Body committedUTC/相关字段，再以原HostStoreOperationReceiptBodyV1及serializer.seal/encode_receipt重封真正schema合法Body/wrapper/域H。随后重做SEND request中的NO_IO ordinal/H和原wire；以SEND_UTC经原RunProviderReceiptV1、usage/Entry encode/hash生成原canonical结果/physical leaf，重算原op/version/result域H；更新SEND Body request/result/committedUTC及相邻时prior_receiptH/原对应头，经原seal/encode后更新F各头/长度/leaf bytes/H。不能以8b占位hash或新F0编码代替完整实字节，不调用writer/rows helper/DB/Host。

进入待测入口前，另用原decode/reencode/hash核两Body/请求/结果/Entry/leaf均canonical且摘要链闭合；除指定时间边外其余F关系合法，再直接调用decode_canonical_f_candidate_v1核code/block/offset/零candidate，等号正例比全部12值。不得把旧坏hash的早拒算时间测试。另用完整重封多错模型同时坏issued下界/错序，断言(i)先报，不混上述四单目标。此为待实施验证要求，本轮未生成/执行。


H只测证据工具，不能将mockPID、短child、import guard称Host/A2/DSO/服务资格。已接受mapping向量只适用于子算法，不造authenticated proof。结构不合法最大预算案例可检前置拒绝；不能填padding或改原canonical codec制造“上界业务合法”假正例。

## 9. 分阶段baseline、精确源码及封盘门

**以下全部是未来要求，不是本轮actual结果。** Root另建/准许隔离树后先核HEAD/tree/status。先物化A既定controller/test并保存完整来源/实际正文/全stat9+flags+SHA，冻结源快照、配置及命令manifest，才启动首baseline tool；不能先用未留档临时脚本采baseline，也不能等B才交执行者。每次working运行前固定实际sourceguard；各stage final独占新物化，首次失败停不热改。工具检查自身也无豁免。

固定路径简称：

- F1=dayu/host/host_store_v3_operation_contracts.py。
- F2=dayu/packaging/host_store_v3/runtime_broker_handlers.py。
- F3=tests/application/test_host_store_v3_first_send_intent_owner.py。
- F4=tests/application/test_host_store_v3_send_intent_commit_capture.py。
- F5=tests/application/test_host_store_v3_first_send_intent_projection.py。
- C=tests/application/test_host_store_o20_f_codec_access.py。
- V=workspace/tmp/o20-canonical-f-decoder-20261123/validation_controller.py。
- VT=同目录test_validation_controller.py。
- D=dayu/services/internal/o20_canonical_f_decoder.py。
- DT=tests/services/test_o20_canonical_f_decoder.py。

|阶段|sourceguard/strict精确include、expected filesAnalyzed|cold-import guard|pytest与完整coverage源集合|
|---|---|---|---|
|A-baseline，尚未改名|F1..F5+V+VT恰7，尚无C/D/DT|仅原codec/依赖，旧名字，无candidate|只VT；V/VT每源完整line≥80且branch≥80，excluded0|
|A-final，六符号改名后|F1..F5+C+V+VT恰8|仅改名原codec/依赖，无D/DT|只C、VT；C/V/VT每源完整line≥80且branch≥80，excluded0|
|B-final，A接受且Root另准后|F1..F5+C+V+VT+D+DT恰10|原codec/依赖加本次真实D及__file__/SHA|只C、VT、DT；C/V/VT/D/DT每源完整line≥80且branch≥80，excluded0|

B入口baseline是**已实际接受的A八源及其strict/pytest/coverage原证据**，不是假称又运行一次“B-baseline8”。先双NOFOLLOW/fullstat9/flags/bytes/SHA核A8仍等accepted pins，变动STOP。D/DT为新行为，不编造旧版本baseline；获准物化后先冻结全部10源/B配置/命令manifest，B首tool actual strict分析10，不能借A历史8计数充B结果。B由Root另GO启动，stage枚举不授门；A不得为controller覆盖率提前实现/导入candidate。VT在A的模型只检证据生命周期和原codec目标，固定未来B路径字符串不是执行B；不足80则补A可合法执行的工具反例，不越门。

各stage sourceguard另列只读依赖/原向量/GO/config/实际argv来源，dependency pins不混成7/8/10个include源码，README不计代码。before/after逐件相等、required集合精确闭合，不能用glob发现结果称完整；枚举失败partial/completefalse且保首错。保存实际include/extraPaths、filesAnalyzed/errorCount/warningCount、argv/PID/wait_rc、JUnit tests/failures/errors/skipped和逐源coverage covered/total/missing。expected7/8/10只是目标，actual数或来源不等即拒，不能改常量凑绿；各stage JUnit实际非空且failure/error/skipped全0，不预填测试数/PASS。

原项目config未strict，五旧巨型文件现状未知。A-baseline7首次输出是必要前置，不能预言零；用既有绝对Node+官方pyright/dist/index.js、Python3.11、正确隔离树根/内部模块/实际V目录extraPaths及相对include；不走Pythonwrapper/dist-dist，不disable reportPrivateUsage，不Any/object/cast/ignore压诊断。**baseline现存诊断阻碍触及文件strict通过即STOP，带完整raw、文件/规则/源码回Root裁定；无新增诊断不是PASS，不带残余错误推进rename/B。** 新工具自身baseline错同样保留，不自动扩大五文件修复。A8/B10各actual strict0error/0warning、count正确；Ruff E9,F63,F7,F82对同stage include actual0。辅助source如需新增先报Root集合变化，未另准不执行或隐藏tmp脚本。

新增源按表各完整line和branch分别≥80/excluded0，不以平均替单源。旧五文件仍rename-only，以全body双向归一AST/内嵌脚本AST、逐literal/domain/error/SQL不变及原向量核；不刷Host运行覆盖或称巨型文件整体≥80。原owner/capture/SQLite tests不执行；超rename即停。A的codec-access正负只在A-final，整F/M01及B-G组只在获准B的DT执行。

所有工具命令由本单新controller执行：固定真实cwd/argv/env allowlist/source SHA，启动前预开stdout/stderr原始FD；Popen后立即保存实际PID，同一对象真实wait。非零结果先为primary，再做各项IO收尾，不能先解释工具JSON/XML。KNOWN且raw同步、各close和双FD全文hash完成后才解析；UNKNOWN不封活流、不造rc/健康终端、原PID/argv/未封路径保留，禁止重启。命令历史与当前失败context分开，failure carriers贯穿raw/commands/sourceguard/audit/terminal尽力，所有secondary有序且不掩原错误。证据工具引用e9与strict-audit-r4原始接受来源，不把旧测试数迁移为本单。

未来运行仅新树workspace/tmp/o20-canonical-f-decoder-20261123/owned子目录；不创建 /Users/wsk/workspace fixture前缀，不用任何实际存储/服务目录。pytest按stage精确选VT／C+VT／C+VT+DT；无conftest/插件自动加载，显式COVERAGE_FILE和JUnit输出。覆盖率覆盖上述新增源集合，不用旧DB合并；如多进程coverage，先全部producer真实退出，再稳定FD快照到本次OEXCL durable副本、分析副本合并，原raw不写，不合并UNKNOWN或旧cohort。实际command manifest固定实际Node/pyright/Python/Ruff路径及源pin，不凭进程名或编造PID确认。

working可保留失败迭代；最终只一次materialize source-final+完整inputs/config/validation source，所有新authority O_EXCL|NOFOLLOW持FD，size0/nativeflags64必须在ANYbody之前，0444/fsyncfile与父、双独立NOFOLLOW fullstat9/flags/bytes/SHA；只最终64不是逐syscall历史证据。raw-beforeparse顺序及creation实际记录随源一并交数据审，不能追录快照。最终首次验证失败立即停、保所有原raw/context，不热改/自动新版本。源before/after等、实际strict/JUnit/coverage/原向量与新文件hash齐全后独立source/data review，Root才可接受本有限slice；本计划没有预填未来hash/build/GO/成功回执。

## 10. 仍未获准及完整目标

G1原Job/admitted会话真实caller与认证通道、G2完整definer/安装/历史closure导出与离线充分性、G3真实Linux TCB owner-rootFD/ACL/部署准入仍未关闭。纯parser/内部命名/候选投影不发明auth success，不把文件同SHA或PG登记相等当来源。S0b只读完整包仍historical_completion=UNKNOWN；本parser不改变它，也不从PG/QA/当前scope补旧origin。

下一步顺序是本计划独审→Root决定A实施→A接受→Root准许B→B独立审/本地slice接受；原owner补G1/G2精确来源合同、G3部署验收另门，之后才可规划完整S1 trusted relay/history和S2真实F服务。原F要先在PG外独立write-once持久并读回；历史expected_host由已获准业务父键独立读取当时原F/原origin，不能用retained/PGproof/hash/path自循环。最终仍需原四写、原lease/第二时钟/真实登录、ACK未知冷恢复、C1/O01/Q31及Q32同批；不会把纯decoder永久当全部目标。R8/C3前置门序及原peer自动拒绝STOP硬保持，无重试/替代/根改名绕过。

本R2轮仅新建plan-r2.md、actual-inputs-r2.json、fix-r2.md；原R1/review/pins不编辑。没有执行源码import/parser/测试/Host/DB/文件算法/服务/Clock/VM/PG/network/资格，没有创建新worktree/修改index/原文件。既有23源与新基线原件维持，实施与runtime均未授权。封定后停交独立planreview。
