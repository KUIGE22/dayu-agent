# O20 G1/G2 原来源合同只读发现 R1

**这是source-backed inventory与下一步规划输入，不是新ABI/owner冻结、实现GO、审查接受或来源资格。** S0b aggregate已由Root接受本地commit19ce80b5a54b8054c483b57830df96cf85c5bf42，接受记录547078e2c5d2305684b8ac98cbdcb2aac119a8b29411130d1c892046645dc2f9只证明候选算法与证据，不消除G1/G2/G3。推荐下一步先规划有限canonical-F纯decoder/投影，再由原Host/A2与历史owner分别提出同源交付和历史closure合同；完整trusted relay/history success继续BLOCKED。不能通过新UID、DTO、callback或qualified类型填补。

## 原件绑定与读法

源树 W = `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-B1-Isolated-Install-Recovery-ACL-worktree-20261122`；HEAD dbfb970689f704d570fd18635105e7b8b842f6cb，tree7d0b5a58ef535f953f9427283fad0da1757c9ea5，当前working/index clean，与旧23源索引相同。原actual-inputs.json的23项已分别两独立NOFOLLOW FD全读；fullstat9、flags、长度/SHA与旧pin逐项相等。不是换到S0b新树、旧alias或Git copy后偷换源。完整精确records见本目录actual-inputs.json，SHA 6979058a76b4c764fb3f5973330fdc770f438950ad04e1a2a419aaf30d4fd04e。

关键原源（下文行号均W中此字节版）：

|文件|SHA256|
|---|---|
|dayu/packaging/host_store_v3/runtime_broker_handlers.py|fd602c3113c53d3bee326647c9e8d5978cd52a926f5cc90567de4974f78514d7|
|同目录runtime_broker.py|c57c5b3e5eb4181bfe5e80006ac111b5170c450c8d137702a00e9f8c9de8c880|
|同目录receipt_archive.py|d82b2a67a7b0d89cf1e06e9296ddff6fa386364d08b7a0fd86346ebcd4dd1975|
|dayu/host/host_store_v3_operation_contracts.py|8b8917882a9155b8113ea701595c23d265762b44ee999d4575f471be6c4d047d|
|dayu/contracts/agent_execution.py|6998e84de0673fb6020852df387536954254b608ef2ed0b279eded91a6b32d45|
|dayu/investment/storage/_o20_consumed_send_intent_binding.py|968d3bc91df1d4a5e0534aa1959544d2557be7bd781b853ab3ef18aeb32d7412|

accepted canonical映射553026f3…/e7d0a827…/d3c4ab57…及原主设计6feb0ec2…均在23pin内未变；已接受plan-r2 SHA8e6479251c6fb3d94f9a4c760203d612e85359dd81054c6af2b515ee1e92f149。原R0只用于读取未被R1覆盖的F线表，writer绑定一律用R1，不能恢复R0旧scope-only公式。

本轮只读原代码文本/JSON/AST，无import原模块/调用parser、SQLite/Host/Clock/VM/PG/network或测试。一次系统Python3.9的AST解析因match语法不支持而停止；随后仅用既有Python3.11的ast.parse读源码，未执行源码，未把失败当测试或来源实验。没有读.env/credential。未改源码/index/旧metadata、未跑任何peer/FD资格实验。

## 真实活scope及已有数据流

1. handlers:8370–8388 `_observe_host_store_first_send_origin_v1(held,connection)`要求原登记写根/实际rw连接、原活动事务/query_only0/user_version/catalog，读取原writer，经scope/generation重核取得12项scope observation。这是**首写前本地期待**，不是可持久授予的认证token。
2. :8652–8688 `_capture_host_store_first_send_commit_v1(workspace_root,origin,request,*,deadline_monotonic_ns)`精确类型与原request wire检查，在同一 `_hold_host_store_receipt_history_v1` 中重新读取scope并等于origin；调用capture body，只有owner/物理根健康退出后才返回detached capture。业务失配先让owner正常退出，物理失效仍优先。它不是公开broker操作、完整F或冷历史恢复API。
3. :8593–8649 body按NO_IO全局ordinal+原receipt SHA查找，按SEND原semantic key唯一查找；核NO_IO早于SEND、两request authority相同、两索引相同；同读根逐列验证runs、escrow、0/0 leaf (:8520附近source函数)，不是只读两个A0就认首叶。_verify_applied与head校验后，返回scope12、definition短元组、两个A0完整wrapper/request/result与各摘要/位置/post epoch/root/M、authority13、provider-request指纹、原leaf bytes/hash和本次writer heads。
4. :8234–8275 history先全SEALED再LIVE、定义链核验，非ROTATING才yield owner；finally必 `_discard_evidence`。snapshot:7469起固定独立ro SQLite事务、SHARED generation fence、目录scope、inspector/deadline与进程线程；退出先关scanner/cursor/rollback/connection，再scope/fence与inspector.finish。清理无法证明则quarantine/poison保generation到OS退出，不构造健康结果、不自动修复。
5. :7750–7907 owner有原archives、scan、短lookups；read_ordinal/find_operation/_read_ref都重核活scope。SEALED从原已验archive buffer跨度取wrapper并重核segment；LIVE按同SQLite snapshot物理行恢复规范wrapper。scoped对象每个属性先核lifetime；退出后不能再从这些对象取来源。captured definition只有segment/ordinal/receipt/op/post_M短事实，**不含三个definer原wrapper**；这些仅活owner.read_ordinal时可得，需要原owner另定导出时机/保留合同。

当前固定handlers内AST：capture和observe无直接调用表达式；history的直接调用仅8676 capture入口。此发现限该文件，不泛称全repo不存在动态/其它caller，更不据定义存在认定runtime已装配。公开runtime_broker仍唯一NOT_ACTIVATED回执，不能新建F进程绕它激活。

## canonical F逐块来源与缺口

沿已接受原线表顺序：域29 + route112 + scope181 + definition244 + authority466 + fingerprint32 + 双A0上限262504 + leaf8228 = cap271796。保原域/UUID网络序/大端长度/原bytes，无新增F0编码或签名。

|F块|活scope已有|尚需原owner交付/批准|
|---|---|---|
|域 DAYU_O20_STAGED_HOST_SEND_V1单NUL|accepted线表常量|whole-F encoder/decoder产品函数尚无，不用通用canonical frame充当它|
|route：installation/ledger/admission/invocation、DB/relay OID、version/intent|capture没有这些登记/外部业务父键|原Job/部署/A2 route与B1登记的逐项绑定、真实callee/login及当时admission活性/floor；PG仅授权，不供expected F|
|scope5H/dev/ino/schema/bitmap|scope observation12含此块及defining locator|保存当时原观察，不能用当前stat换旧值|
|三definition|capture仅短tuple；owner活时可读原ADMIN A0|三个原wrapper/安装规定顺序与M链的导出，不把枚举值自行规定transform顺序|
|authority13|原request/capture有完整tuple，agent_execution:5487/5857检查标量|检查明确“不进行H4真验”；tuple/DTO绝不认证实际Host/A2来源|
|provider fingerprint|request与capture原bytes32|与PG发行request指纹各核各源，不混同|
|NO_IO/SEND两个A0|各canonical wrapper、原request/result、域SHA、source/local/global locator、post值均可得|原会话对应、admission floor/祖先完整性与完整原byte交付；不能用wrapper裸SHA代receipt Body域SHA|
|leaf1..8192+H|capture原物理leaf[18]/[19]，原ReceiptEntry和物理列已核0/0|保原bytes并用agent_execution既有parse/hash复核，不从JSON重编码原leaf|

request原接口在contracts:3458/3502/3542，是Host逻辑请求CBOR，不是整F decoder。_first_send_request_wire返回(raw,request域SHA,semantic key)，原域DAYU_HOST_SEND_INTENT_REQUEST_V1+NUL及u64长度必须保留。receipt_archive:1342/1393只解原Body/wrapper，:877按原Body域+u64长度哈希；不能由纯decode成功认证来源。leaf原codec在agent_execution，由handlers原import明确指向，无新leafparser需求。

## 12字段与91B完整映射

|稳定字段|独立原值/必要关系|
|---|---|
|writer_binding_sha256|原ledger UUID16+admission UUID16+capture.scope.scope_sha256原32；SHA256(ASCII DAYU_O20_WRITER_BINDING_V1+NUL共27B ||16||16||32)，恰91B；ledger/admission不在capture，必须来自原route/登记|
|operation_receipt_ordinal|send.ordinal正signed i64，非段内/no_io/最新W19|
|operation_receipt_sha256|send.receipt_sha256→hex；原Body域SHA，非wrapper裸SHA|
|request_sha256|send.request_sha256→hex，原request wire域与u64长度复核|
|result_sha256|send.result_sha256→hex，原结果域/op/version复核|
|writer_epoch|send.post_writer_epoch，等于send全局ordinal，不能用observed_writer_epoch替代|
|post_root_sha256|send.post_business_root_sha256，独立核Body key12；不同于post_M/chainhead|
|request_ordinal|原leaf/ReceiptEntry及实际列核0|
|lifecycle_ordinal|原SEND结果ReceiptEntry/实际列核0|
|provider_request_fingerprint|capture或SEND inner key3原bytes32，核ReceiptEntry；不混PG发行指纹|
|send_intent_receipt_bytes|同次原physical leaf，1..8192；与SEND结果规范语义/bytes一致|
|send_intent_receipt_sha256|原leaf hash；既有dayu.agent.provider-receipt/v1单NUL域，不用裸文件SHA替代|

投影成现有12字段DTO属于Service侧，不让Host反向import投资storage。纯12字段相等/epoch校验存在，不是loader/来源认证或四写；原4cff consumer not-ready不能由候选FS接受解除。

## origin八角色与历史closure边

INSTALL_LEDGER/ADMISSION/JOB_GRANT/ADMISSION_BOOTSTRAP/AUTHENTICATED_DELIVERY：现capture和history owner均不产生这些完整原授权bytes；B1五参12列RRRO仅提供登记快照，不能替代历史安装/授权原件。必须保当时旧admission/previous代际/原floor/入场/relay通道事实；ended旧admission不要求重新active，新admission不能盖写旧原件。

DEFINER_WRAPPER：三份原ADMIN wrapper可在活owner读，但capture已返回值没有它们。HOST_INSTALL：原accepted安装/bootstrap身份/登记档案需原安装owner指定精确必需集合（非空连续refs的shape不能证明已齐）。HISTORY_CLOSURE：owner:7971起有所有SEALED原canonical envelope+P15 checkpoint、四域/index/receipt链、prepare/finalize、prior segment/archive root；:8063起核整个LIVE物理行、BEGIN/token/operation索引、W19/count/clock fold。需要清楚导出哪些**原bytes**、何种canonical LIVE表示、物理来源/当时头、进入/退出重核与保留回执，才能离线复核；不能直接序列化私有FD/connection/_proof对象或只保存两个wrapper冒称完整closure。

closure至少要关联：安装/ledger→原admission/previous/bootstrap/floor→授权job及完整parent→原authenticated delivery→scope/fence/catalog/M/三definition→跨segment PREPARE/FINALIZE/prior/root/索引与必要BEGIN祖先→原NO_IO→原SEND→实际0/0leaf→原F及同K首件→历史独立expected_host。当前writer heads是本次扫描终点，不替代SEND事件post值；后来更长历史可不同。哪些完整history能缩成充分closure、所需格式及离线验证算法尚未获准，本报告不替owner决定或裁剪。

## 写S1 G1/G2计划前的具体决定清单

|待决定|负责原边界与必须给出的交付|
|---|---|
|G1真实接线点|Host/A2 owner给同步Job与原admitted会话的具体caller/生命周期；observe在原写事务中、capture在原提交后且首叶窗口内，何时交relay，如何处理健康退出失败/取消/ACK未知。现只有函数定义不能宣称已装配|
|G1完整交付合同|冻结route/登记/父键与原authority13/原caller的认证事实来源、实际transport operation与消息格式；不接受调用者上传capture/proof、验证bool/callback、测试signer或新peer资格替代|
|G2活scope导出|原历史owner决定在discard之前如何抽取definer/SEALED/LIVE及必要祖先材料；返回仅原owned bytes/稳定身份/绑定，不传FD/SQLite owner跨层；退出失败不发布complete|
|G2离线充分性|逐role必需原件清单、LIVE规范表示、closed祖先/安装/admission/floor重核规则、历史变更后验证语义；明确缺件/冲突/ROTATING/期限/poisoned的分类。不能只凭manifest ref全覆盖认真实closure齐全|
|G2资源与保留|原Host全history可大于候选manifest64KiB/items256/单件16MiB/总64MiB；需目标cohort实证或另审profile，不能截断。G1首捕原F及origin先独立持久，再四写；旧缺件不能从PG/QA补造|
|G3不混本轮|实际root opener/UID/OID/ACL/DB/profile/保留管理员边界与部署验收另门；S0b trusted-rootFD算法不认证ACL或真实存储owner|

## 推荐下一有限规划，不缩最终目标

先单独提出S1-PURE候选计划：精确整F有界decoder/结构检查与原codec复用、91B投影和12字段关系；输入始终未认证bytes/explicit candidate，输出不含Qualified/Verified来源旗标、不开放服务或调用capture/history实际入口。仅未来另GO下用synthetic字节做截断/错长度/错域/重复尾字节/UUID/超cap/错hash/原codec/投影负例；现在不实现不测试。S0a分帧/origin codec及S0b文件算法已有接受不等于整F decoder完成。

同时由原owner拟G1/G2两个明确source-backed设计附件，逐上表补caller/原通道/原材料/closure与退出成功发布条件，继而独审。完整S1可信relay/历史loader整合仍BLOCKED；纯算法接受不能给S2服务put/load或O20四写/Q32许可。纯历史loader以原业务parent定位独立原F，不接受retained/PG proof/hash/path作来源，不重新调用首叶窗口capture补旧origin。目标仍原F先独立持久、真正来源验证、独立expected_host再原四写/Q32同批链，不能被拆成永久只做codec。

本轮只创建此两文书，完整G1/G2/G3、原peer永久STOP与R8/C3/原用户门序保持。无ABI/owner冻结、资格实验/重试/绕过、代码/SQL/测试/服务或提交；封定后停。
