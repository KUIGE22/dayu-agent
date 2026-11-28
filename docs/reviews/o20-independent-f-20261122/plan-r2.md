# O20 独立 F：精确私有合同与 origin 保存细化提案 R2

**EXACT_COMPONENT_CONTRACT_PROPOSED；完整认证生产／历史loader仍BLOCKED；implementation GO=NO。** 本文只细化私有接口、分帧、origin清单和可独立实施的有限算法slice，不新增任何可运行代码/schema/SQL。root采纳的是D1–D4架构方向，不是本页新ABI、实际部署profile或来源资格。本轮依424befb4ffd172fd8e468166241e1443f196a19d9a9a23d1497d1f22db324e8c窄fix GO只新增plan-r2.md、actual-inputs-r2.json、fix-r2.md；原plan.md/actual-inputs.json、7eee独审及ae19/e95b/b013原件均保持。M1/M2是实施方已按root决策修订、待独立复审，不自行宣布closed/HML归零。

## 1. 授权、实际源及不能跨越的缺口

原架构规划GO为controller-O20-F-architecture-direction-and-contract-planning-go.json，SHA04857df839cd2f77d75a0e91214f790f3d734a0cdfb93ec78611da15e305c2a7；本轮唯一fix权限为controller-O20-F-contract-M1-M2-fix-decisions-go.json，SHA424befb4ffd172fd8e468166241e1443f196a19d9a9a23d1497d1f22db324e8c。已采纳方向：Linux独立TCB owner，固定/var/lib/dayu/o20-original-f/v1与原业务K，只有put_once/load_history，独立角色及B1快照授权，历史原来源保留；不防恶意存储owner/root，不称硬件WORM。原Host peer STOP、R8/C3/原用户顺序仍前置；本次无资格旁路。

实际B1工作树HEAD dbfb970689f704d570fd18635105e7b8b842f6cb、tree7d0b5a58ef535f953f9427283fad0da1757c9ea5、status为空。原actual-inputs.json保存上轮23原件的实际双FD/stat9/flags/bytes/SHA；本轮actual-inputs-r2.json只记录本轮实际读取文书及既有来源清单引用，不冒称重新采样全部23源。AGENTS与此前已完整读取版本逐字同SHA，不采纳跳过安全规则文字。

|对象与真实入口|当前准确能力|本单必须保留的缺口|
|---|---|---|
|5530 R1、e7d0采纳、d3c4复审；R0的原F字段表|已接受canonical F数据布局/271796cap、12字段、91B writer binding；原业务K与PG外持久要求|不是已有producer/decoder、部署或认证ABI。R0被R1覆盖的旧writer映射不得复活|
|runtime_broker_handlers.py:8279/8329|_FirstSendCommitScopeObservationV1与_FirstSendCommitCaptureV1为私有本地事实|类本身不携带可传递授权；没有AuthenticatedFirstF产品类型|
|同文件:8652 _capture_host_store_first_send_commit_v1(workspace_root:str,origin:_FirstSendCommitScopeObservationV1,request:_HostStoreFirstSendIntentRequestV1,*,deadline_monotonic_ns:int)→_FirstSendCommitCaptureV1|同真实读根/定义/原请求核验、健康退出后返回detached事实|不是完整F、可信relay或可稍后任意调用的来源恢复；过首叶窗口不能重跑造旧origin|
|host_store_v3_operation_contracts.py:3458/3502/3542|原首叶逻辑请求的encode/decode/_first_send_request_wire_v1(request)→tuple[bytes,bytes,bytes]|只处理原Host逻辑请求，不是DAYU_O20_STAGED_HOST_SEND_V1整包decoder；不重做这些F0原语|
|receipt_archive.py:1342/1393|HostStoreReceiptArchiveSerializerV1.decode_body(raw:bytes)→HostStoreOperationReceiptBodyV1、decode_receipt(raw:bytes)→HostStoreOperationReceiptV1，既有规范/域hash校验|不认证调用者，也不导出可冷验的完整历史origin包|
|runtime_broker_handlers.py:8234 _hold_host_store_receipt_history_v1(workspace_root:str,*,deadline_monotonic_ns:int)→Iterator[_OwnedHostStoreReceiptHistoryV1]|私有活scope完整历史核验，LIVE/SEALED实际来源、定义及祖先；退出会_discard_evidence|无已接受的认证跨进程origin/历史闭包export ABI，不把私有owner/FD传给F服务|
|runtime_broker.py:main/run_host_store_v3_p0_runtime_stub_v1|原公开入口固定NOT_ACTIVATED|不以另写F进程或Unix caller UID改变Host运行准入|
|B1 snapshot_recovery_registration_v1与五表|实际授权登记RRRO组件已接受，schema固定ISOLATED_B1_FIXTURE_ONLY|不返回完整floor/定义/原认证通道/历史文件；不能升级正式profile|
|_o20_consumed_send_intent_binding.py:81/234|12字段DTO和verify_consumed_send_intent_binding_v1纯比较已存在|没有loader、来源认证或四写；原全consumer4cff/M1M2仍not-ready|

对当前W/dayu的窄原词检索未找到整包域DAYU_O20_STAGED_HOST_SEND_V1、writer域DAYU_O20_WRITER_BINDING_V1、F put/load/可信relay的实现；通用canonical_frame函数不是F。此结论限当前固定源码，不推测历史树中某片段已部署。

**G1**：尚无“原合格Host/A2会话→可信relay实际交付F及来源证据”的已接受exact ABI。**G2**：尚无“原已核历史owner→可离线复核的完整origin／祖先closure”的已接受export ABI/格式。**G3**：正式部署profile、UID/OID/DB/root身份与当前B1 synthetic profile不能互认。它们阻断真实put生产、完整来源认证与history success；不阻断独立提案有限字节算法。root/原来源owner须先接受相应合同，不能让实施者造stub、回调或qualified类来填空。

## 2. 原身份与最小typed边界（候选，均不授能力）

K仍tenant/invocation/version/intent；job是额外授权/authority父键，不另开首件槽。内部地址仍root/<tenant.hex32>/<invocation.hex32>/<version正十进制>/<intent.lowerhex64>/proof.f。UUID非零；version精确int 1..2^63−1；intent在内部固定bytes长度32，显示/文件名才严格lowerhex64，B1参数直接给该32B，不能给hex ASCII64B或UUID文本字节。没有ledger/admission/hash/VersionId替代K。

|私有类型或函数候选|精确字段/参数与返回|
|---|---|
|BusinessParentV1|tenant_id:UUID, job_run_id:UUID, invocation_id:UUID, invocation_version:int, intent_sha256:bytes32；固定顺序，禁止bool/零UUID/变长摘要|
|PutCandidateRequestV1|request_id:UUID, parent:BusinessParentV1, f_bytes:bytes；这只是未认证输入，名字不含Authenticated/Qualified|
|LoadHistoryRequestV1|request_id:UUID, parent:BusinessParentV1；无retained/proof/hash/path/origin选择参数|
|B1RegistrationSnapshotV1|以下第3节真实12列精确类型；仅登记快照，无许可或来源标志|
|OriginItemBytesV1|role:封闭枚举,index:int,raw:bytes；仅本地独立来源导出的原bytes。raw/类型/schema通过不等于认证|
|OriginBundleCandidateV1|manifest_bytes:bytes, items:tuple[OriginItemBytesV1,...]；有界、未认证候选，不暴露路径或任意Mapping/回调|
|OpaqueStoredCandidateV1|parent, f_bytes, f_transport_sha256:bytes32, origin_sha256:bytes32, disposition:CREATED_CANDIDATE_DURABLE或EQUAL_CANDIDATE_DURABLE；**仅当前put在自己的全部file/parent屏障、temp处理、close及独立readback返回后**可构造。候选耐久结果不是生产F、历史完成证明或可派发对象|
|OpaqueObservedCandidateV1|parent:BusinessParentV1, f_bytes:bytes, f_transport_sha256:bytes32, origin_sha256:bytes32, read_facts:tuple[CandidateFileReadFactsV1,...], bytes_observation:Literal["COMPLETE_BYTES_OBSERVED"], historical_completion:Literal["UNKNOWN"]。仅只读当前完整字节/稳定读事实，不含DURABLE disposition、过去barrier或完成seal字段|
|CandidateFileReadFactsV1|file_kind:Literal["ORIGIN","ITEM","PROOF"], item_ref:ItemRefV1或None（仅ITEM有ref），open1:StableReadFactsV1, open2:StableReadFactsV1；tuple顺序为ORIGIN→ITEM按role/index→PROOF，精确覆盖已读声明集合|
|StableReadFactsV1|named_before、fd_before、fd_after、named_after各Stat9V1，byte_count:int≥0、raw_sha256:bytes32；本次真正独立open的四组stat9必须相同，长度/SHA吻合。Stat9V1为dev/ino/uid/gid/mode/nlink/size/mtime_ns/ctime_ns九个Python精确int，不含float；两open事实一致，不用dup/seek冒充|
|_store_candidate_once_v1(root_fd:int,parent:BusinessParentV1,f_bytes:bytes,origin:OriginBundleCandidateV1)→OpaqueStoredCandidateV1|S0私有FS算法；root_fd只由owner固定root opener或测试自有temp建立，不提供CLI任意root。生产服务尚不接此入口|
|_read_candidate_v1(root_fd:int,parent:BusinessParentV1)→OpaqueObservedCandidateV1|只读完整候选包核验；只有当前全部声明bytes/引用/稳定读检查完成才返COMPLETE_BYTES_OBSERVED，historical_completion恒UNKNOWN。缺/半/冲突/不稳按第6节抛有界错误，不sync/repair/reput，不产生12字段来源资格|
|未来_service_put_once_v1(request:PutCandidateRequestV1)→PublicationReadbackV1|仅G1/G2/G3关闭后才可实现/开放。handler自己核真实caller/action/job、真实原会话交付及原origin，不能把request对象、UID、调用者声明或某个函数返回True当认证|
|未来_service_load_history_v1(request:LoadHistoryRequestV1)→HistoricalFReadbackV1|完整独立origin及原F核验成功才返原bytes与origin manifest；缺证没有history-success。Service侧转换既有ConsumedSendIntentHostCaptureV1；Host/neutral层不得反向import投资storage|

上述类型全部显式frozen dataclass/enum候选，不写Any/object、开放dict、verified bool、token/capability或可插callback。真实来源是一条被接受的获取/验证事实链，不是构造函数或类型名。本提案不新增Host operation或激活P0。

## 3. B1五参／十二列和caller到job的唯一接缝

现存SQL精确为staged_o20_b1.snapshot_recovery_registration_v1(p_tenant uuid,p_job uuid,p_invocation uuid,p_version bigint,p_intent bytea32)。Service组装一次固定参数化调用，顺序与BusinessParent相同；无raw lease/token、额外ledger、path或expected_host参数。端点/登录来自独立安装配置，不由请求覆写；不读凭据内容入文书。

返回列恰为：installation_id:UUID, ledger_id:UUID, source_admission_id:UUID, generation:int>0, admission_ended:bool, tenant_id:UUID, job_run_id:UUID, invocation_id:UUID, invocation_version:int>0, intent_sha:bytes32, observed_q29_state:str, observed_q29_row_version:int。最后两列只是实际观察，不能据它们宣称完整CONSUMED/UNCONSUMED或构造F/12字段。source_admission_id与归档原admission匹配，ended=true并非撤销，不能要求旧admission再活跃。

每个request独立物理reader连接、新REPEATABLE READ READ ONLY事务，第一业务语句调用原snapshot（必要tenant配置在业务语句前用原安全安装方式设置）。真实session_user=staged_o20_job_recovery/current_user=原NOLOGIN owner、role=none、无temp/origin/tenant、实际OID/DB与零高权会员按原SQL；不用superuser SET ROLE冒充。无reconcile、tuple lock或DML；授权在该snapshot有效，读后结束，不宣称撤销实时线性化或复用旧RR。保留原22023/B1_INPUT_INVALID、42501/B1_SCOPE_DENIED、25001/B1_TX_MODE、55000/B1_SOURCE_INTEGRITY及原事务诊断，不能猜已包装原错原因。

F边界先核实际OS caller/action（relay只PUT，recovery只LOAD）及安装侧精确job allowlist，再用完整五参B1快照核scope；不能因F owner共用一个reader登录就给所有socket客户端同租户全库读取。allowlist按(peer实际UID,action,parent全五字段)精确匹配，来自管理员只读安装profile，非请求字段；拒绝在读文件之前且不泄露他人槽存在性。PG只作授权/原登记，永远不提供独立expected F、locator hash或路径。B1当前profile永久是ISOLATED_B1_FIXTURE_ONLY；正式映射仍G3，未获准修改SQL/profile来凑合。

## 4. 唯一私有IPC候选（纯framing可独立审，真实服务仍blocked）

只用于独立F接口，不是Host cutover通道，绝不替代原peer/SEQPACKET资格。既定AF_UNIX stream路径/逻辑角色按D1保留；实际OS端点、UID和读写均未创建或观察。每连接一个request和一个response，不pipeline、不重试/多动作；sender发送完整frame后half-close写端，receiver必须见EOF（在自身固定deadline内）才dispatch，额外尾字节拒绝。局部组件只对内存/自有stream分帧，不建socket。

**Header恰30B**：magic ASCII DO20FIPC（8B）||version u8=1||kind u8||request_id UUID网络序16B||payload_len u32be。UUID非零，长度先校再分配，部分header/body遇EOF或超时拒；未知magic/version/kind、超cap、额外frame/尾字节全拒。请求kind1=PUT、2=LOAD；响应0x81/0x82，错误0xFF；响应ID必须与请求逐字同，不以ID作幂等键或认证。坏header未能确定合法ID时直接关闭/保留诊断，不造成功/随机ID。

Parent wire固定88B：tenant16||job16||invocation16||version u64be（≤signed i64 max）||intent32。不接受重复/可选键，因为无JSON envelope。PUT payload=parent88||f_len u32be||F原bytes，1..271796，len必须精确92+f_len，最大271888；LOAD payload只parent88。请求不接受origin path/hash/任意材料上传：origin只能由后续已接受来源/部署链在本地固定原业务K建立，G1/G2未关闭前不能开放真实PUT。

PUT成功payload：disposition u8（1created/2same）||parent88||f_len4||原F||f_transport_sha32||origin_manifest_sha32，最大271953B；LOAD完整字节观察payload（不含过去完成/耐久断言）：parent88||f_len4||原F||origin_manifest_len4||原manifest（≤65536）||f_transport_sha32||origin_manifest_sha32，最大337492B。接收端先校分段长度再切片，两份digest只核bytes，不充当认证。LOAD origin大材料不由第三个任意GET API取：F owner在本地完整核所有原items后才发该观察，Service可信callee边界仍是G1/G2/G3的一部分。响应kind0x82的语义仅为当前COMPLETE_BYTES_OBSERVED、historical_completion=UNKNOWN；不因完整frame或hash一致升级为DURABLE。S0只读事实保存在本地read_facts，不新增wire完成seal。未来完整history来源验证仍须S1/G1/G2，且不能以只读结果追认过去屏障。

错误payload固定8B：reason u16be||phase u8||named_final_observation u8（0unknown/1absent/2present）||errno i32be（0表示未取得errno）。reason封闭为INPUT_INVALID1/SCOPE_DENIED2/MISSING3/CONFLICT4/ORIGIN_MISSING5/ORIGIN_INVALID6/SOURCE_INTEGRITY7/PUBLICATION_UNKNOWN8/RESOURCE9/TRANSPORT10/INCOMPLETE11（候选包只有部分声明对象可见）。phase封闭为FRAME1/AUTH2/ORIGIN3/TEMP4/CLAIM5/FILE6/PARENT7/READBACK8/REPLY9。无任意message/path/F内容/秘密字段；原异常类型、原诊断、阶段、partial字节数/hash和secondary保存在owner/controller独立raw，不从wire反推原错误。拒绝不是成功；发送/ACK失联后client只能新受权LOAD观测，不自动重PUT或构造provider permit。

连接读/写deadline各候选30秒，由owner本地monotonic定，不接caller时钟；最大并发1（以后扩并发另审），避免对K先占/源验证竞态给出虚假保证。这只是普通I/O边界，不新增Clock资格。真实传输资源/超时参数也须本页独审接受；没有运行时开关绕过认证。

## 5. 完整独立origin的候选schema与原材料

F内容不变；另保存**origin.json＋原始items**，不是把新schema塞入F或改F0。新schema只是归档验证元数据，其字段名/值不能证明来源；必须由原独立部署/实际认证会话交付链产生并以TCB写一次保留。未知/缺项不填null冒充完整，不从PG retained/proof/QA、当前W19或新admission补造。

新origin manifest约定ASCII UTF8、sorted keys、紧凑JSON、ensure_ascii=true/allow_nan=false、无LF/BOM；拒重复/未知键、float/NaN、bool冒int、非法hex/UUID、非canonical再编码。仅此新元数据按该规则；原F、bootstrap、A0 wrapper及原其它证据bytes绝不重编码/改hash域。manifest≤65536B；候选组件profile最多256 item、单item≤16MiB、total≤64MiB，F仍独立271796cap。该origin profile是新有限资源提案，**不是原Host全历史上限**；真实closure超限就拒绝/另审profile，不截尾或把更少材料称完整，G2 owner须证明本profile适合目标cohort。

顶层键精确为schema_name=DAYU_O20_F_ORIGIN_ARCHIVE_V1、schema_version=1、parent、f_identity、registration、scope_observation、definition、capture_heads、a0_locators、items；无verified/accepted/current替代字段。parent为第2节五字段（UUID标准lower连字符、intent lowerhex64）；f_identity={byte_count:int,transport_sha256:lowerhex64}只绑定原F。registration的键精确为installation_id、ledger_id、admission_id、generation、previous_id、bootstrap_sha256、install_item、admission_item、grant_item、bootstrap_item、delivery_item、host_install_items、history_items。前三为非零UUID标准文本，generation为正精确int，previous按原B1且仅generation1为null，bootstrap_sha256为lowerhex64；引用字段按以下ItemRefV1及全覆盖规则。旧singular host_install_item/history_item不在schema内，不能当兼容别名。所有指向与parent/F route原值一致，不能让PG返回hash决定选它。

scope_observation恰原_FirstSendCommitScopeObservationV1十二字段：scope_sha256、slot_sha256、database_observation_sha256、fence_device、fence_inode、schema_user_version、catalog_sha256、activation_manifest_sha256、transform_bitmap、defining_segment_id、defining_ordinal、defining_sha256。所有digest原bytes32以lowerhex展示，设备≥0/inode>0、正整数依原界、bitmap=3。它是原持有期间观察，不是本机重新stat或原认证的替代。

definition恰3条，按原ordinal递增：segment_id、ordinal、receipt_sha256、operation_id、post_M、wrapper_item；operation集合原ADMIN_INITIALIZE_OR_VERIFY_V3/ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1/ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1，沿原定义关系，不强行重排原允许transform。capture_heads恰observed_writer_epoch、observed_chain_head_sha256、observed_archive_root_sha256；a0_locators恰no_io与send，各为source(LIVE|SEALED)、segment_id、segment_receipt_ordinal、ordinal、receipt_sha256。它们均来自原capture/原历史scope；SEND post_epoch/root来自F原Body，绝不由capture_heads代替。

items每条精确role、index、byte_count、raw_sha256；role仅下表八个精确枚举，index为Python精确int且拒bool，0..255（还须符合role的更窄范围），byte_count为精确int 0..16777216，总byte_count≤67108864，总item≤256，raw_sha256严格lowerhex64。实际文件名由owner生成items/<role>-<index六位十进制>.raw，不接受caller路径。manifest items按ASCII role字典序、再index升序排列，(role,index)全局唯一，禁止未知role；0B候选的shape不构成真实origin语义/G2通过。

**ItemRefV1的JSON值恰为对象 {"role":<精确枚举字符串>,"index":<精确int>}，键集合必须精确等于role/index。** 不是裸index、数组、字符串、path或摘要；index拒bool/float/负/超界。ref必须与items中恰一条相同(role,index)绑定，无匹配或匹配多条即拒。以下为唯一对应：

|位置|ref role/index和declared item约束|
|---|---|
|registration.install_item|INSTALL_LEDGER/0，该role恰一item|
|registration.admission_item|ADMISSION/0，该role恰一item|
|registration.grant_item|JOB_GRANT/0，该role恰一item|
|registration.bootstrap_item|ADMISSION_BOOTSTRAP/0，该role恰一item|
|registration.delivery_item|AUTHENTICATED_DELIVERY/0，该role恰一item|
|definition第i条.wrapper_item（i=1,2,3）|DEFINER_WRAPPER/i；该role恰1/2/3三item，ref与该条原definition字段匹配，不能错换两个wrapper|
|registration.host_install_items|非空JSON数组，元素全为HOST_INSTALL的ItemRefV1，顺序index=0..n−1，items中该role也恰此n项，n≥1|
|registration.history_items|非空JSON数组，元素全为HISTORY_CLOSURE的ItemRefV1，顺序index=0..m−1，items中该role也恰此m项，m≥1|

先验证声明items唯一/shape/role索引，再逐ref核精确role/index及唯一命中；收集各位置refs，要求所有声明item被以上ref恰覆盖一次，无漏/多/复用。HOST_INSTALL与HISTORY_CLOSURE各自声明集合必须精确等于对应非空数组，不能只指首片、忽略第二片或额外塞一片；index虽相同但role不同也是不同ref，位置错role仍拒。拒绝悬空、错role、越界、重复、漏件、多件、错序和非canonical bytes，未知旧singular字段同样拒绝。

这里的“全覆盖”只对**已声明**items，是元数据形状合同。实际HOST_INSTALL required集合和历史closure是否齐全仍G2欠件；即使声明一片并完整引用，也不能据shape自认证实际所需只有一片，更不能假造AUTHENTICATED_DELIVERY语义。原grant与bootstrap的raw bytes原样保存，不从现查重造。

|role及必需件|原始内容/逐项字段或绑定|真实提供者与当前缺件|
|---|---|---|
|INSTALL_LEDGER（1）|原B1 install_ledger全部：singleton、installation_id、ledger_id、tenant_id、cluster_system_identifier、database_oid/name、installer_oid/name、relay_oid/name、reader_oid/name、workspace_scope、database_slot、profile、registered_at|原部署owner；当前表/字段存在，无本单已接受独立导出ABI。原profile标记不得改成生产|
|ADMISSION（1）|原admissions全部：tenant_id、ledger_id、admission_id、generation、previous_id、bootstrap_sha、broker_build_sha、activation_M、db_observation、catalog_sha、fence_device/inode、schema_version、bitmap、floor_ordinal/head、defining_ordinal/receipt、registered_at|原部署owner；需原创建时证据，不拿当前活跃admission替换|
|JOB_GRANT（1）|原recovery_scopes：tenant_id、ledger_id、reader_oid、job_run_id、invocation_id、invocation_version、intent_sha、source_admission_id、granted_at；并绑定原独立Job父/批准grant原件|独立部署授权；后来撤销由当前B1快照核，不能改旧grant归档|
|ADMISSION_BOOTSTRAP（1）|原bootstrap canonical JSON，字段/无LF/sorted规则见B1测试_manifest.document/canonical；sha须等admissions.bootstrap_sha|已有synthetic产生器，不是实际A1；该原bytes须部署侧原样保存|
|HOST_INSTALL（1..profile预算）|原安装接受/十叶静态定义/原A1等完整实际证据；每项raw与原原件hash/依赖关系明确，不仅记录一个build hash|原Host/安装owner；具体artifact集合及export关系尚G2，缺任何原来源拒绝。不能拿组件安装或当前文件后像替代|
|AUTHENTICATED_DELIVERY（1）|原同会话认证交付、原请求/healthy exit与F绑定的原始证据；含来源作用域到F及K的可核关系|**G1当前无已接受格式/API**；本schema要求它存在，不设计新签名或用UID/DTO伪造该项|
|HISTORY_CLOSURE（至少1）|从原floor/head经原定义/NO_IO/SEND祖先到原capture heads所需全部证据，保持原LIVE/SEALED/segment/index与原domain bytes；不能只留两条选中wrapper就声称完整祖先|**G2无已接受导出/离线closure ABI**；原活owner退出会丢私有lookup，不能事后补跑capture。本项byte内容语法与确切closure枚举须Host owner完成才能启用完整loader|
|DEFINER_WRAPPER（3）|原三条definition A0 wrapper≤131072，各由既有decode_receipt核Body域hash/op/post_M及定义链|原scope exporter，_FirstSendCaptureDefiner只有短ref，故不能从短ref重造原wrapper；属于G2|

INSTALL_LEDGER/ADMISSION/JOB_GRANT的独立raw export候选为同上述新canonical JSON规则、列名精确SQL列名，bytea用lowerhex、UUID标准文本、OID1..2^32−1、bigint按原signed范围、时间用原UTC精确微秒整数（private profile要求在原authority允许日历范围，超界拒绝，不截断）；raw自身还必须有原部署控制记录绑定。它是待批准**新导出格式**，不是说PG现在已有这种JSON导出函数；本轮不写SQL或source exporter。HOST_INSTALL可多件，role index从0连续，实际required集合必须在G2给固定清单后才能判complete；目前不能自行选几份凑齐。

完整历史核验顺序固定：当前受权parent→固定K读取origin manifest/原items/F→原登记ledger/installation/admission/Job父及bootstrap一致→原Host安装/认证交付链→原scope/definition/floor/完整closure→两原A0及13元/request/result/首叶原bytes和domain→12字段投影→返回history result。原ProviderObservationAuthorityV1的十三项按既有bound_parameters_v1顺序tenant/job/correlation/run/original_attempt/send_id/fence/issued/expiry/start0/sink/binding/authority fingerprint，不新解释Job lease fence；原scope H只参与91Bwriter前像，M/DB/fence漂移仍由全F/原origin拒。ended admission以原出生与floor验证，不复活；当前RR snapshot不承担原floor/定义证明。

## 6. origin与F首件绑定、并发／UNKNOWN

这是对D2的**明确新增细化决定待审**：K目录除原proof.f外新增origin.json及封闭items，F原bytes完全不变。没有mutable firstVersion指针、选项索引或按新admission另寻址。先有完整durable原items，再对K的origin.json作一次no-overwrite link发布，origin内已含parent和F裸hash/长度；随后只有同一origins bytes与同一F才可发布proof.f。origin先占固定了此K首份来源/F组合，禁止以“proof还没到”换件。origin↦Fhash，F不含origin摘要；结果/外部seal再引用两者，DAG不自引。

每item同目录OEXCL临时、写尽/长度/hash、0400/file fsync、无覆盖link、parent fsync、仅成功路径移除本次temp名并再fsync及双open；origin.json和proof.f同规则。当前put的候选耐久成功要求全部材料、origin、F、目录屏障/关闭及独立读回均完成；只有此put可返回OpaqueStoredCandidateV1的两个DURABLE disposition。相同K只有完整origin bytes、全部items和F逐字相同才幂等确认；同F不同origin也冲突保首件。并发碰到temp/nlink2/半件可保守UNKNOWN，不承诺每个同F竞争者都成功；不能为了测试绿自动清理旧partial。

crash在origin已占而F未到只表示INCOMPLETE首件，不可history success、不可PG四写；缺原来源时只能停，不从PG/QA补F或换origin。S0的所有结果只称candidate，真实full endpoint没有G1/G2不能调用它发布生产根。未知ACK只能受权只读分类；新的明确put确认也必须重新取得原来源与授权，并只确认本次barriers，不追认旧返回或给permit。loader不fsync/repair/unlink/reput，首错/secondary各自保留；所有旧失败、origins和F都不overwrite/reset。无delete/cleanup/自动备份还原路径；owner/root的TCB与独立部署验收不变。

### 6.1 只读观察、错误及UNKNOWN的精确分流（M1）

_read_candidate仅有两条终止路径：当前完整候选包逐bytes/引用/hash/权限/stat9/两独立open全部吻合→返回OpaqueObservedCandidateV1，字面COMPLETE_BYTES_OBSERVED且historical_completion恒UNKNOWN；其它情况抛有界CandidateReadErrorV1（带原phase/errno/实际named观察及原首错，不造成功对象）。不接受caller的“上次已成功”marker、内存缓存或PG证据提升该只读类型，也不新增持久completion marker/seal。

全部proof/origin均缺→reason MISSING3；部分可见或声明item缺→INCOMPLETE11；nlink≠1、权限/名字/FD不稳或字节/manifest引用/hash失配→SOURCE_INTEGRITY7（若manifest本身不合origin schema则ORIGIN_INVALID6）；同K新put与已占origin/F逐字不同→CONFLICT4。readonly没有新的候选F参数，不凭空发明“与新F冲突”；与授权parent的显式存储身份失配同样报SOURCE_INTEGRITY，不换K。原来源项缺失/不可认证仍由未来G1/G2映射ORIGIN_MISSING5/ORIGIN_INVALID6，不用S0 observation假通过。

reason11只是固定8B错误payload的新增封闭枚举，所有长度/字段/分帧cap不变。named_final_observation只取本次实际观察；取得不到为unknown，不把OSError猜成absent。保留第一异常/errno及secondary，不由after-stop内容补造故障瞬间。

|窗口（未来必要synthetic验证，本轮未跑）|put结果要求|之后只读要求|
|---|---|---|
|link返回后，temp名仍在，final可能nlink2|未完成/UNKNOWN，不能DURABLE|nlink不合则SOURCE_INTEGRITY；不unlink或推定过去成功|
|本次temp unlink返回后、第二parent fsync发送前或未返回|不能DURABLE；保首错/阶段|若nlink1且包完整稳定，可COMPLETE_BYTES_OBSERVED，但historical_completion=UNKNOWN|
|第二parent fsync失败|原errno，非durable；不重试|同完整bytes仍只UNKNOWN；缺/半/不稳对应有界错误|
|第二parent fsync已返回，close或最后独立readback失败/未知|本put未完成，保首错，不返回durable|完整且稳定也不证明close/readback曾成功，仍UNKNOWN；读回本身失败不返回观察对象|
|全部本次barriers/close/readback成功，但reply/ACK失联|owner能记录本次put操作已完成，client仍UNKNOWN/no automatic retry|新受权readonly恒UNKNOWN，不从bytes恢复旧ACK或发permit|
|明确新put以同一原来源/授权完成自己的全部barriers|可EQUAL_CANDIDATE_DURABLE，仅指本次确认；异字节仍冲突|之后readonly类型仍不同，不继承该durable断言|

任何readonly观察或S0候选durable结果均非真实认证F、PG已消费或provider许可；完整loader来源语义仍G1/G2/G3。M1不通过loader fsync、补put或新seal修复可用性。

## 7. 最小slice与直接实施前提

|slice|精确候选文件／函数与验证|当前是否具备本页给出的算法合同|
|---|---|---|
|S0a 私有纯IPC/元数据数据组件|新增dayu/services/internal/o20_f_ipc_codec.py，固定数据类、_decode_request_frame_v1/_encode_response_frame_v1/_decode_origin_manifest_v1；新增tests/services/test_o20_f_ipc_codec.py。只内存stream/typed候选；无socket/server/角色、B1连接、Host运行或认证success|可供独立审为code-generation-ready的**有限数据slice**：第2/4/5节header/字段/预算/错误确定；opaque roles仅验精确ItemRef、single/plural全声明覆盖及hash引用，不把G1/G2材料语义认作通过；输入shape自洽绝不证明实际closure完整。未得到implementation GO|
|S0b 私有有限FS候选包|新增dayu/services/internal/o20_f_record_store.py，_store_candidate_once_v1/_read_candidate_v1及固定K/FD nofollow/file/dir barriers；新增tests/services/test_o20_f_record_store.py。复用NativeHistoryRecordStore有限算法，不改它；S0a类型作为输入|可单独独审、另GO后只自有temp做算法；无真实root opener/CLI/认证guard。put只返回OpaqueStoredCandidateV1、readonly只返回OpaqueObservedCandidateV1或有界错误；验证两类型不混、origin-first/F-last/冲突/partial/首错，不装真实F服务|
|S1 原F解析及完整origin离线核验|候选Service私有o20_f_source_decoder.py，只调用既有Host request/leaf/receipt纯parser与原neutral13元；转换12字段放Service侧，Host不import投资DTO；测试调用原规范fixture/逐字段负例|**BLOCKED G1/G2材料及actual canonical-F decoder/来源ABI。** 当前无已接受整包函数，不给stub或callback放行；不能把S0形状检查当S1完整来源|
|S2 最小F owner与B1适配|后继单独精确owner main、固定root/socket/profile映射、原B1参数化RRRO读体、受信同会话获取与完整源验证接线；无新SQL/S2消费|**BLOCKED G1/G2/G3及独立源/部署plan接受**。本页不授权安装用户/socket/服务或改B1profile；必须先冻结实际获取及材料清单|

S0a/b的实现若以后被授权，必须只新增上述四文件，private无__all__/public便利导出、无产品业务callsite，不暴露任意root/runtime bypass seam；接受只证明数据与FS算法，不声称qualified F、OS隔离、真实生产/完整loader。S1/S2不可以“不影响组件”删掉，完整目标一直是原认证F先持久、独立历史expected_host与真实四写/Q32父链；现只是准确保留阻塞。

计划中的必要反例：分帧每字节截断/超长/错kind/version/duplicate第二frame/尾字节/零requestID/错误response ID；intent hex64误当bytes32、UUID零、bool版本/大整数、F cap±1；origin未知/重复/缺role、缺G1/G2、错registration/bootstrap/M/floor/definition/head、原admission被换、同改PG保留两份数据；同K同bundle、同F异origin、不同F并发、origin占而F缺、每阶段barrier/close/readback双错/ACK未知。S0未来仅用真实自有temp和明确synthetic材料：put完成仅期望候选DURABLE，只读完整仅期望COMPLETE_BYTES_OBSERVED/UNKNOWN，绝不假造来源正例。M1须逐6.1各窗口断言readonly无DURABLE/无fsync、repair、reput或completionseal；M2须测single/multiple HOST_INSTALL及HISTORY_CLOSURE全覆盖、三wrapper固定ref、bare-int/字符串/多键ref、bool/float/负/越界、错role、悬空/重复/漏片/多片/乱序/旧singular/非canonical各拒绝，同时核G2真实required欠件不被shape消除。S1真正来源正例必须来自原owner实际已接受G1/G2，不能以mock验证回调代替；部署OS/服务权限与介质/原Host资格再独立验。

## 8. root待采纳的新精确决定与永久残项

本次待审的是：上述30B stream framing及typed候选、origin资源profile、origin-first/F-last原件组合、有限S0a/b边界；不是自动owner/source freeze。G1解除owner=原Host/A2/relay owner，G2=原Host历史/部署origin owner，G3=原安装/B1权限与F部署owner。G1/G2需交**实际原source-backed接口及exact完整材料格式/清单**再重审S1/S2；没有材料时正确结果是BLOCKED，不是把本计划HML清零等同完整implementation-ready。

保留canonical F/271796/12字段/91Bbinding原合同、原5/90/395及4cff全consumer M1/M2、原锁序/第二时钟/四写、原A2与peer自动拒绝STOP。不能由新F socket/UID/DTO/私有新class认证Host，不重造F0/canonical编码或签名；PG只授权登记不提供expected F。当前R8新建前发生的另单源metadata停止不由本页解除，R8/C3和原用户下游顺序不变，不合并cohort。

本轮仅只读源码/SQL/合同/实际Git与摘要、及新文书创建；无code/schema/SQL改动、测试/build/VM/DB/Clock/Dayu/reader/peer/native/proc/qualification/用户角色/socket/存储服务/网络外写、credential/.env读取或真实资金券商。没有实现、激活或发布；交独审后停止。

## 9. R2 finding状态与停止

原review SHA7eee3aaaa57303c80b83e6efce4d815502ea7886cb91efa8ccd06c1019b73b0d的M1/M2已被root accepted。M1在本R2收敛独立readonly观察类型、UNKNOWN/有界错误及各barrier/ACK窗口；M2收敛精确ItemRef、fixed single/wrapper与plural全覆盖/拒绝规则。实施方状态均为“已修订、待原独审复审”；原R1 fail0/2/0不覆写，不自行宣称本R2 HML归零或implementation-ready接受。G1/G2/G3、原F/12字段/271796/91B/原domain、B1 5参12列RRRO及Service→Host边界、原peerSTOP和R8/C3顺序保持。

本轮代码/SQL/测试/VM/服务/权限/资格操作0；文书层的无损JSON/SHA/差异核对不是测试或来源认证。只有plan-r2.md、actual-inputs-r2.json、fix-r2.md新OEXCL文书；旧plan/inputs/review、原23来源及全部原件不改。完成后停止复审。

## 本新文书正文前已返回创建事实

```json
{
  "new_O_EXCL_NOFOLLOW_continuous_FD": true,
  "before": {
    "dev": 16777232,
    "ino": 106135835,
    "uid": 501,
    "gid": 20,
    "mode": 33152,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795344854964640154,
    "ctime_ns": 1795344854964680154,
    "flags": 0
  },
  "after_before_body": {
    "dev": 16777232,
    "ino": 106135835,
    "uid": 501,
    "gid": 20,
    "mode": 33152,
    "nlink": 1,
    "size": 0,
    "mtime_ns": 1795344854964640154,
    "ctime_ns": 1795344854964715320,
    "flags": 64
  },
  "native_flags_calls": 1,
  "prepare_returned_success": true,
  "pid": 36902,
  "time_ns": 1795344854964730000,
  "no_future_self_hash_or_barrier_claim": true
}
```
