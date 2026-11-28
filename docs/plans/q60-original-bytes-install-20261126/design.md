# Q60 原文整块安装与后置目录验收设计

日期：2026-11-26。任务33；状态：设计交付，尚未实施、未取得安装许可。

本任务只新建本文件；没有启动 PG/docker、运行测试/pyright/v7、修改既有文件或暂存/提交/推送。
下文“必须”“应”描述待实现契约，不表示已有代码具备这些能力。
`installable=false`、`live_acl_verified=false` 保持不变。

## 1. 依据、动机与选择

裁定真源为 [安装策略裁定](../q60-owner-decisions-20261126/ruling-original-bytes-install.md)
和 [六条 A 裁定](../q60-owner-decisions-20261126/rulings.md)。二者同时生效：新策略撤除逐函数语义门禁，
没有把后继选版、复杂目录手术、外部依赖或 ACL 的未决项自动批准。

直接证据支持改变策略：正文报告的 SQL 49 项累计只有5项 JSONB闭域可通过，PL 561项没有完整语义放行；
I1/I2解决运行内来源能力，不能补齐一般返回转换、PL语境绑定和完整节点映射。
S1/S2/S3/S4各自的57/30/250/40项结算仍为零通过，且这些分区不能另加到561之外。
相关原始报告保留于 [正文报告目录](../q60-body-verifier-20261126/)。
这里接受较弱但明确的命题：**可信原安装程序在固定环境执行后，实物目录和保护面符合已签发契约**。
不再声称证明了每个函数正文的所有调用点、控制流和类型转换。

不选择从 Q60 根内重新跑0008/0009/0010整条迁移：它们是已安装的前沿，0010还有持久 authority/anchor 协议；
也不选择任意原文件全部提交给数据库：P1、original395、recipe、full34等原件混有前沿重复对象、事务包装或非正式片段。
**选择固定原文件块／原 selector 组为执行块**，保留每段原字节和原发布次序；
仅对完整文件都属于获批写集且无事务控制的资产采用整文件块。
“整块”是取消逐语句语义复证，不是许可执行原文件中未批准的其它内容。

阅读依据还包括 formal目录的 README、closure-install-plan、dependency-closed、f0-provided、native-check、
runtime-obligations-v5/v6 README、dependency-closed-v6 README，以及四个现有执行器源码。
早期 closure-install-plan 的 CONTRACT_BLOCKED 是当时状态；当前强准入执行器已以真实0010/I与M3组合为前提。
实施时依当前原协议验真，不能从早期说明推导重新放宽准入。

## 2. 执行块及6,898单元映射

### 2.1 当前输入身份与计数

只读解析当前磁盘 `body-order-f0-provided-v1.json`：6,900活动来源步骤、6,898执行单元；
一个递归单元包含 `a000:s1413/s1686/s1766` 三个成员，故步骤比单元多2。
活动步骤引用138个不同源路径。图的 SHA-256 为
`c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680`；
关联 `install-order-f0-provided-v1.json` 的 SHA-256 为
`21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8`。
这些图用于历史覆盖映射，不能自行成为新策略的执行权威。

| 互斥旧单元集合 | 数量 | 新归属和执行方式 |
| --- | ---: | --- |
| `external:original-0010-real-I-and-M3-0009` | 1 | `ADMISSION`；真实同根前沿验收，无SQL资产块 |
| `a015:*` | 3371 | `P1:<原区间组>`；原表、约束、索引、RLS/ACL原顺序；扩展创建映射外部验收 |
| `a000:*`（三成员递归组只计1） | 1895 | `NATIVE395:<原区间组>`；完整函数及其原owner/revoke等动作，不按正文语义拆解 |
| 其它 `aNNN:*` | 1605 | `ASSET:<资产ID>:<原区间组>`；依原发布调用顺序、原文件内次序执行 |
| `provider-input-v2:*` | 12 | 六对原CREATE/OWNER，映射提供方原文件块；不能漏掉补集或执行两次 |
| `generated:00..12` | 13 | `GENERATED:<ID>`；每块原CREATE、OWNER、REVOKE三个动作，共39动作 |
| `barrier:p1-complete` | 1 | `P1_ACCEPT`；安装块阶段验收，无SQL资产块 |
| 合计 | **6898** | 完整覆盖账；不是6898条SQL，也不是6898个成功对象 |

活动集之外的 `a015:p2443` 单独保留在 `EXCLUDED_F0`，不再计入6898。
历史全源统计6925 SQL动作／4218结构创建记录／4207唯一kind/name是不同口径；
不能拿它们直接当新包对象数量或把DO内部动作视为零对象。

### 2.2 精确映射规则

实施切片S1产出新的不可变发布清单，包含完整 `unit_map`，本设计规定其生成算法而不伪造已签发SQL包：

1. 将旧图每个unit的全部member联接活动策略，取固定资产路径、资产字节数/SHA、UTF-8半开selector和片段SHA。
   generated联接既有生成清单；frontier/barrier单独分类。未知来源、多重归属、遗漏成员立即拒绝。
2. 每个来源成员必须有且仅有一种处置：`execute`、`external_verified`、`baseline_provided`、
   `unselected_implementation`、`diagnostic_excluded`、`blocking_unresolved`、`assertion`。
   后四种不得伪装成执行成功；有必要消费者的未选实现/诊断排除不得导致静默缺依赖。
3. 给每个批准资产固定原发布阶段及文件内selector顺序。连续且语义上完整的安装区域合成块，
   同文件非连续区域保留有序区间数组，不重排字节、不重写CREATE、不删除函数内部语句。
   块ID为资产ID和区间组摘要，映射记录每个member在块内的区间/动作序号。
   provider补集若已被块覆盖，仍记录旧ID映射，但原字节只发送一次。
4. 只有获批排除、原安装阶段边界、外部前置边界、通配DCL检查点、复杂DO及guard升级前像检查点可切块。
   需要把函数/DO拆内部才能执行时，拒绝该方案。递归三成员保持同一个原子宏块，可能包含三个原文段，
   沿受信原安装路径使用其必要配置，配置变更必须固定及恢复，不能现场放宽check_function_bodies。
5. 构建块级依赖与原发布顺序。旧requires/引用图用于遗漏审计，不能作为完整正文绑定证明；
   每条边显式保留、映射到块内位置，或附原路径替代证据及理由，禁止无解释删边。
   合并导致块级环则在完整selector边界细分；真正跨资产递归只能签发联合原文块，否则阻断。
6. `unit_map`必须覆盖6898个唯一unit和6900个唯一member，生成物展开39动作也有逐动作映射。
   源文件区间覆盖账另列原始文件全部未选区间及理由，防止块之间夹带未纳管语句。
   正式包执行块数由这些区间和必需检查点决定，**本设计不把138条路径冒称138个可执行块**。
   S1须给出确切块数、逐ID映射和未决数，未决非零不得发起完整安装验收。

具体排除：P1中的F-owner角色、Q01原26块及F0已提供索引；original395的BEGIN/COMMIT、E角色及旧schema授权；
parent-delta、bootstrap诊断后缀、fixture definer桥、synthetic会话、测试seed、job-owner-access诊断补丁；
recipe/full34仅取已有固定来源定义区间。原始文件不修改，排除项不能靠运行时IF EXISTS、吞42P07或字符串替换实现。

### 2.3 保留和退出的检查

保留来源双读/SHA、原锁、同物理连接/根事务、前沿准入、块依赖完成记录、失败停止、原生错误链、
预算/取消、ACL/DO/guard检查点、目录全差量、writer及数据不变量。
原DDL自身断言继续原文执行，尤其三个guard前像DO必须紧邻对应后继，不能只验最终正文。

退出安装门禁：`verify_executor_body`、逐函数typed/body handler、手写PG表达式语言闭域、
逐调用点/PL AST/返回转换完整证明及其ProvenanceRegistry语义消费链。
新块执行器不能调用旧 `execute_ordered_step` 再注入一个“永远通过”的handler；旧函数语义明确要求逐步验后。
旧creation_slice筛选执行、ordered_prefix连续前缀、dependency_closed仅eligible部分且主动rollback的探针原样保留。
新正式入口必须走独立、明确命名的原文块路径，不能把探针跑完改flag当安装器。

## 3. 原锁、根事务和准入

部署前置阶段经原协议形成真实公开头 `0010_agent_run_outcomes`、M3私有头 `0009_human_sessions`、
真实PBFEI历史、carrier与owner-controlled anchor。0008/0009/0010不在Q60根中再次执行；
F0 authority provision的持久尝试和文件anchor不强塞进Q60事务。

Q60安装仅在上述已验收前沿上开启**一个顶层事务、一个独占物理连接**，使用既有
`acquire_migration_lock`及真实 `MigrationLockWitness`；每块前后、验收前、receipt前复核
`assert_migration_lock`，拒绝嵌套事务/外来连接/伪见证。沿当前原F0和M3准入调用链核实目录与authority，
不能只查两个版本字符串；复用目前真实I准入，不复制过滤版F0 checker。

事务内依次：前置验收与B0 → 原文块及限定检查点 → 全目录/数据验收 → 自有receipt → 最终复核 → 单次COMMIT。
禁止块内COMMIT、ROLLBACK、SAVEPOINT、自治连接、非事务DDL、CREATE INDEX CONCURRENTLY、安装端生成器及外部I/O。
DO内部PG异常子事务不等同宿主可恢复执行点；其可能效果必须在固定控制语句契约中列出。
任何SQL/Python验收错误、预算耗尽、取消或BaseException都结束整根，不捕获后继续下个块。

receipt须是F0受控扩展契约显式接纳的对象及元数据写集，不能stamp公共Alembic头、伪造I或更改M3历史。
Q60新增对象及新→旧依赖按既有受控扩展机制登记；旧对象列/正文/ACL变化不得藏进新增对象列表。
成功后必须继续通过原F0 I态与M3准入及重复init。若现有扩展接口不能表达新包/receipt，先阻断，
另立明确契约切片，不能临时跳过检查或触碰另一会话human_session写集。

迁移锁只约束遵守协议的参与者。安装窗口须部署方独占DDL权限，保护表取得原协议要求的锁；
数据零写验收需阻断并发业务DML。目录前后读均使用可见最新提交的受控连接策略，
不得用旧repeatable-read快照掩盖并发变化。不能排除不合作DDL/角色变更时不得验收。

## 4. 后置目录验收算法

### 4.1 先签发期望，后读取实际

发布包包含：资产/块清单、unit_map、排除清单X、外部前置E、精确新增集合N、
旧对象允许转移U、内部依赖集合D、权限矩阵A、保护集P、环境描述、预期目录投影及采集器版本。
U默认空；每条必须逐对象列明before/after字段、来源和裁定，不接受schema前缀或“所有依赖边”通配允许。
receipt对象及自动伴生对象也必须出现在清单中。

期望描述符由固定原安装路径在独占参考PG形成，经独立重放/原文与目录人工复核后封存，
**目标库不能把自身after目录重新签成expected**。参考安装初次输出只叫候选，无法被来源或裁定解释的行保持阻断。
两个参考实例按逻辑身份交叉比较，记录环境与原安装测试依据；无覆盖依据的原路径列为未闭合假设，不能写“已证明可信”。
签发清单有独立固定摘要；发布包变化新建版本，不覆盖历史pins。

### 4.2 两种比较视图

`Craw`：同一实例根前/根后/回滚恢复用的目录原行视图，保留OID、subid、owner/ACL、所有声明目录字段；
规范JSON固定编码、空值与数组顺序，排序稳定，保存完整内容及SHA，不能只留摘要。
这不是数据库物理文件、WAL、统计信息或OID分配计数相等证明。

`Clogical`：跨参考实例与目标实例用的结构视图。将用户OID引用双向解析为
`(kind, schema, name, identity-input-types, subobject)`；函数保留完整输入模式/类型及重载，
子列用物理attnum和列描述共同标识。保留原始OID及映射表，任何未解析地址、歧义身份、重复逻辑身份均拒绝。
TOAST/数组/隐式索引等用父对象与结构角色映射，不因名字像系统生成而忽略。
不能对所有数字做替换；常量Datum、typmod、排序选项、列顺序/删除槽都原样保留。
表达式node tree中的OID只按已声明PG16字段schema解析；未知字段或不能精确映射的表达式阻断，
不借用旧有数值canonical或字符串去空白宣称等价。

### 4.3 采集范围及对象描述

从整个目标数据库用户对象和相关集群角色开始采集，不能只扫新增schema。
至少覆盖原capture_table_catalog已有范围，并补齐下列目录/字段，先冻结查询schema：

| 范围 | 必须覆盖 |
| --- | --- |
| namespace/关系 | pg_namespace、pg_class、pg_attribute、pg_attrdef、pg_type；kind、persistence、owner、reloptions、物理列顺序/类型/typmod/collation/dropped/default/identity/generated、复合/数组关联 |
| 约束/索引 | pg_constraint、pg_index、pg_am、opclass/family、amop/amproc、collation；键/FK目标与动作、CHECK/谓词/表达式、valid/ready/live、排他/唯一/排序/include、依赖及TOAST |
| 例程 | pg_proc全声明字段、pg_language；kind、精确ABI/OUT/TABLE/SETOF、prosrc/probin/prosqlbody、安全/volatile/strict/parallel、config/default/variadic/support/cost/rows、owner/ACL；不只pg_get_functiondef文本 |
| 触发器/策略/规则 | pg_trigger、pg_policy、pg_rewrite、pg_inherits、分区目录；精确函数/表绑定、ALWAYS状态、事件、WHEN/args、RLS/FORCE、角色/命令/permissive、规则/分区定义 |
| 安全 | pg_roles的非秘密字段、pg_auth_members、pg_default_acl、数据库/schema/表列/sequence/函数/type ACL、安全标签；PUBLIC、grantor、grant option、membership admin/inherit/set及角色属性 |
| 全部依赖 | pg_depend和本库相关pg_shdepend，边的classid/subid/refclassid/refsubid/deptype均保留；同时取新对象出边和旧对象入边，不仅沿新对象闭包单向扫描 |
| 外部与环境 | pg_extension及完整成员、pg_event_trigger、语言/转换/操作符/类型I/O/core bindings、数据库编码/locale/collation版本、PG镜像/二进制身份、server_version_num、GUC和连接角色 |

ACL同时保存原ACL字段（含NULL）与展开后的有效授权；不能把NULL和空ACL混同，也不能只比grantee。
核心/扩展实现目录读前像并在验收时再读，安装自身的任何系统目录修改均不允许。
采集密码不在范围内，禁止读取或输出rolpassword。
其它全库用户对象类别如sequence、cast、operator、conversion、event trigger、FDW/foreign server/user mapping、
publication/subscription及large object，必须有清单或零差量断言；采集器不能表达的潜在写类必须预检拒绝。
没有“未知目录差量先忽略”的模式。

### 4.4 差量及依赖判据

在同根原准入和E验真后采集B0，块全部执行后、提交前采集B1。
以逻辑身份计算 `Added=B1-B0`、`Removed=B0-B1`、`Changed=共同身份字段差异`，必须同时成立：

1. Added精确等于N，不能只是包含N。Removed精确等于签发删除集（默认空）。
2. Changed精确等于U的逐字段转移；其余基线对象全值/OID不变。
   新对象依赖旧对象产生的pg_depend/pg_shdepend入边作为N附属边逐条声明，不当作任意旧对象可改。
3. N每一对象的种类/签名、定义、owner/ACL、子对象及全部本地/共享依赖等于封存描述。
   自动生成的rowtype、array、TOAST、隐式索引、默认值及其依赖必须全部对账。
4. 全部实际持久依赖等于D（包括出入方向和subid），跨边只能指向N、已验B0或E的明确身份；
   额外边、缺边、错误重载或错误列均失败。核心绑定目录也必须等于受信环境基线。
5. P中的旧writer、原表结构/权限、F0/M3 history/anchor、E及X中应保留对象精确不变。
   角色新建及成员边单独对账；不允许把现有同名角色直接收养。

`pg_depend`只验收PG实际保存的依赖，并不证明字符串正文、PL延迟绑定和动态SQL所有调用目标。
发布清单另有显式外部/动态/延期目标表，按消费者和阶段验其确切签名、定义及权限；有限集合无法声明时继续阻断。
此表来自固定原路径和裁定，不由目标库扫描结果反推“全部已满足”。对运行时动态分支的语义正确性依赖原迁移测试，
不能把“目录依赖精确”改写为“所有函数调用点已证明”。

复杂DO和通配ACL另有块边界前/后快照；最终B0→B1验收不能代替它们的时点证据。
只读断言块要求目录零差量；角色块只允许确切角色行/成员边；目录手术块逐项核指定旧触发器/函数的转移。
每个块发送原文的SHA及backend/xid留账；发送成功和目录验收成功分开标记。

### 4.5 六组裁定的落地

| 裁定 | 新路径处理；仍须的证据 |
| --- | --- |
| generated 13 | 发布端对规格、生成器、完整bundle及39动作独立双核；安装端只读固定SQL。真实复合列顺序/类型/nullable、ABI、owner/revoke验真，禁止现场跑生成器 |
| unparsed 45 | exact ID/SHA动作登记逐条保留。13 CREATE ROLE、角色DO、断言、安装DO、手术DO分别有允许差集；a100:s0003扩展创建移到E。复杂手术无逐项before/after证据继续阻断，不因原文可信而扫掉标签 |
| implementation conflict 12 | 五组同签名含基线/后继，不是12个任意可替换函数。四组按原基线优先、后继逐组单独签发；bounded guard依既有条件链。原writer字节不变为硬约束，未批准后继不执行，其必要消费者继续阻断 |
| extension标签4 | a015:p0002的btree_gist由部署方提供；两条排他约束仍属Q60原文安装并验绑定；P1屏障仍是验收。另a100:s0003的uuid-ossp也由部署方预置，不能只处理四个标签而漏掉实际扩展 |
| cross-migration ACL 5 | 五条原DCL不改写，两个动态helper核真实DO来源/完整签名，uuid_generate_v5核扩展成员与角色；两条ALL FUNCTIONS在原DCL前枚举精确当时全集，核后续新函数另有明确revoke，最终核全集ACL与有效权限 |
| 其余39 | 25 external、11动态范围、3延期身份分账；确认无提供方的默认E，已存在本地候选须补原路径证据。动态集合不封闭、延期角色创建不可达继续阻断，不能给39条统一改external=true |

guard原链为 `a083:s0012 → a086:s0032 → a086:s0033 → a097:s0030 → a097:s0031 → a113:s0030 → a113:s0031`。
跨迁移ACL五ID为 `a108:s0003`、`a042:s0003`、`a132:s0004`、`a023:s0031`、`a122:s0044`。
组之间有重叠；保留原标签及消费者，不能将各类数量随意累加当待装对象数。
五条CREATE SCHEMA是原解析能力缺口，新路径执行原DDL并精确验schema owner/ACL/依赖，不需要继续复刻旧语义解析器。

E每项声明提供方、部署包/版本/摘要、逻辑身份/完整签名、定义、owner/ACL/成员、使用阶段与消费者、
允许被哪一条原DCL影响、独立交付证据。btree_gist在public，uuid-ossp目标为dayu_ineligible_identity；
版本/包摘要须S1现场签发，本文不猜具体版本。目标上同名、版本、schema或成员不符，零Q60 DDL拒绝。
Q60不拥有CREATE/UPDATE EXTENSION权限。a132:s0004原GRANT若改变成员ACL，须在E的明确允许转移中登记；
这是原裁定指定DCL，不许可任意扩展成员变更。外部角色也核来源、属性、成员与非授予能力，缺失由部署方交付。

### 4.6 F0提供和其它排除项

X记录源资产/selector/SHA、原ID、排除原因、提供协议、精确期望描述、消费者边重定向、同根验真证据。
`a015:p2443`的 `dayu_platform.ix_q1_outcome_readback` 仍在原F0强准入根逐字段验真；
F0/P1来源不同字节不能只比SQL文本，沿现有逐对象索引定义核验。通过才映射B0提供；不DROP、不重复CREATE、不计作已执行。
未来其它身份交集无独立定义核验器时拒绝，不能泛化为“存在则跳过”。
Q01的26块、F/E角色及其它诊断排除同样有显式覆盖账；诊断排除对象若目标库实际存在且不在B0/E/N中，
是额外对象错误，不因名字出现在X就从扫描器隐去。

## 5. 原writer及保护边界不变量

安装阶段不调用ledger writer，不生成业务seed，不通过触发器或DO写入旧业务表。
固定原writer文件、selector和打包SQL逐字节SHA不变；数据库writer的prosrc/probin、完整ABI、
owner/proconfig/ACL与触发器绑定也不变。允许安装新例程不等于允许替换已有writer。

采用现有 `m3_state_invariants` 的保护意图，保留完整清单与实际行wire前后像：

- 原144张表身份集必须完整；3张交易表 `shadow_cash_accounts`、`shadow_orders`、`shadow_order_events`
  强制在保护集内，并保留对其它broker/cash/order/fund别名的全用户表盘点。
- 原43张证据表保持非空性要求及完整行字节不变。安装从干净前沿起步时尚未存在者由N纳管且不得暗中seed；
  另用合法原writers形成的非空场景验证43表不变量，不用全空快照冒充业务证据验收。
- 安装/精确重放期间对既有保护表INSERT/UPDATE/DELETE/TRUNCATE及sequence推进零尝试、零持久变化。
  行摘要只证明末态，不能证明没有尝试；独占PG验收用现有独立失败尝试记录机制扩展到原文块，
  计数不随被测事务回滚，拒绝先写后恢复的负例。该机制是隔离取证设施，不改固定生产writer/ACL。
- RLS与FORCE、策略permissive/restrictive、触发器ALWAYS、租户边界及精确EXECUTE面均按基线/封存逐项核验。
  `writes_broker`、live activation及真实资金/下单能力不得因安装获得可达授权。
- F0原lease/ARC守卫、I回执、公开/私有版本头、authority anchor/history保持原准入契约。

144表零写指在各验证阶段前像已存在的原表，不能要求安装新DDL时“所有目录行不变”。
43项M3正式E2E在三项安装验收之后另行切换夹具，逐例保留上述不变量，不能拿安装PASS替代业务链PASS。

## 6. 三项真实验收与取证

每个验收固定同一发布包、采集器、PG16.14镜像/环境和裁定集合；使用自有独占隔离实例，
从原迁移形成前沿，不stamp、不调用诊断bootstrap、不借用其它会话数据库。
每轮完整保存B0/B1/恢复快照、头/anchor/history、外部交付回执、块日志、错误链和数据保护证据。
关闭隔离实例autovacuum并确认worker退出等是取证环境配置，不从生产目录比较中随意删除易变字段。

| 验收 | 操作及通过判据 | 失败与恢复 |
| --- | --- | --- |
| 干净安装 | 前沿+E合法，Q60 receipt/新对象均不存在；单根执行全部批准块，完整后验、有效ACL取证后提交一次。新连接重新准入并逐项读回已提交目录、receipt及不变量；保存提交前后证据 | 提交前任何差异整根rollback；新根原锁下核Craw恢复=B0，新增保留0、数据/头/anchor不变。提交后复核失败不能声称可rollback已提交事务，标记失败并隔离该验收实例 |
| 精确重放 | 使用同一个已提交实例、同一发布身份再次调用正式安装入口；核同receipt和全部目录/E/P，SQL资产执行数=0、DDL/DCL/业务写尝试=0，Craw/行字节/receipt精确不变；再跑真实重复init的原准入 | 无receipt却有目标对象、receipt错版、任何定义/ACL漂移都拒绝；不CREATE OR REPLACE自愈、不更新receipt。失败结束整个本次重放根，原已提交安装保持原状并保存前像对比 |
| 中段失败 | 另一个新前沿实例，在已执行实质DDL、至少一项owner/ACL及控制块后，在清单固定的中段块边界注入真实PG错误；另覆盖Python后验失败、提交前最终验收失败/取消。日志证明注入前确有创建和调用顺序 | 原生SQLSTATE/消息/块SHA保留，后续块执行0，整个Q60根回滚。新连接持原锁逐项核Craw恢复=B0、N/新角色/receipt保留0、保护行字节、双头/history/anchor/E均不变 |

“精确重放”指同包重复安装入口精确无写验真，不要求重新执行会报重复CREATE的原SQL；
发布端从两个新实例复现相同逻辑目录是另一项来源复现检查，不与此混淆。
中段注入是测试设施，不改固定SQL，不用保存点只撤最后一步。还应覆盖缺E/错角色、错误owner/重载、
额外对象、漏REVOKE、通配全集多出函数、错DO前像、F0索引定义冲突和PG原生缺依赖等拒绝向量。

回滚恢复以本轮B0比较，不能与其它容器历史SHA强行相等；跨实例只比Clogical。
断连/COMMIT应答丢失时先标 `commit_outcome_unknown`，从新连接原锁下按receipt和目录确认全装或未装；
未确认不得自动重试原DDL或报告“已回滚”。外部扩展部署早于B0，不随Q60失败卸载。
PG事务不保证sequence nextval、外部文件/网络或任意扩展副作用回滚，因此这些副作用在原文块纳管时必须排除，
不能靠末态目录恢复为其背书。若原路径确需这些行为，本方案阻断，另裁定，不偷偷扩大事务承诺。

## 7. 两个许可字段

`installable`仅在同一签发包/环境/外部前置契约下同时具备以下证据才置真：完整映射无未决；
原前沿与E有效；独立封存期望与精确差量验收；原writer/保护面不变量；
干净安装提交后读回、精确重放、中段失败整根恢复三项全部真实通过。
还须有后继选择和复杂DO等所需签发，不因某个块可单独创建提高。
它的含义始终是“满足已声明E时可安装”，不是任意裸库可安装。

`live_acl_verified`由实际目标/角色/版本的完整ACL证据单独构成：原DCL全部覆盖、逐签名和通配时点全集、
raw ACL/grantor/option、角色成员/有效权限、default ACL、SECURITY DEFINER及path、RLS/FORCE/ALWAYS、
正常角色正向许可和越权角色/跨租户负例。有效权限探针采用权限查询和隔离场景，不能为验ACL向交易表写业务数据。
最终提交后重新核实；目标或membership变更失效，隔离库通过不能声称生产目标也已验证。
它不是安装成功数、2062条DCL解析覆盖或5项正文证明的函数，也不替代installable或43项业务链验收。

报告分开列 `source_verified`、`catalog_verified`、`acl_verified`、`committed`、
`replay_verified`、`root_rollback_exact`、环境/实例身份和证据摘要；不只输出一个PASS。
新包/PG环境/E定义变化必须重做对应整体验收，历史v1–v6和runtime义务报告不改旗标。

## 8. 风险、可信范围与补偿

**承认原迁移路径可信**覆盖：固定来源字节、经签发的片段选择/发布顺序/生成物；
同一受信PG版本下执行DDL、DO和原断言的行为；原迁移自身测试所覆盖的业务语义与动态绑定。
要求保存对应测试来源和适用环境，不因“原件”两字默认所有路径都已通过测试。

不覆盖：被篡改的来源/PG二进制、恶意superuser/hook、未声明扩展/角色、任意并发DDL、
字符串/PL动态分派的所有运行分支、错误原业务算法、真实broker/资金安全、任意网络断连、外部副作用或未来版本。
目录正确不能证明所有SQL正文运行成功，也不能从端点相等推出过程中从未替换；
provenance报告中的子事务替换回滚反例仍有效。这里通过受控独占执行路径和固定原文承接历史信任，
没有再以目录快照证明连续历史或PG分析器等价。

| 放弃的原保护命题 | 补偿与保留的缺口 |
| --- | --- |
| 每函数、每调用点完整语义/类型/转换证明 | 固定原件、原安装测试、封存完整定义/ABI/配置/实际依赖及后续业务E2E；一般PL延迟绑定仍是信任假设 |
| 每条SQL前的typed handler语言白名单 | 原文块发布审计、严格写集、DO/ACL关键检查点、全目录差量；块内瞬时状态由原路径可信承担，不宣称均被观察 |
| CHECK等表达式的独立见证型语义门禁 | 与独立参考实物精确比目录字段/树，拒绝未知映射，保留原强验证器作为旁证；不复刻PG表达式求值 |
| 已登记对象从未替换的正文认证 | 单根独占宿主执行、原文/顺序账、关键边界前后像；没有完整DDL历史证明，报告明确此范围 |

v6首错 `a068:s0031`、42601 near where不能因策略改变宣称已修复。
后续应在新原文路径保留同源错误：若由旧验后辅助语句触发，新路径无该辅助步骤但要通过新目录验收；
若原SQL或其真实前置失败，固定原件仍阻断，另行签发后继，不能自动修SQL。
本任务不运行PG，不对两者作未经调查的根因裁决。

## 9. 实施切片、写集与估计

以下是落地建议，不授权本任务实施，不跨入另一会话写集。每轮指“实现/针对验证/审查修正”一轮，
不是PG探针次数；预计10–15轮，不包括新owner选版等待或源SQL真实缺陷修复。
所有代码切片按项目约束补中文docstring、严格类型、受影响测试、激活venv后pyright及职责内README同步。

| 切片 | 独立完成判据 | 计划写集 | 独占PG | 估计 |
| --- | --- | --- | --- | ---: |
| S1 资产与覆盖清单 | 6898/6900逐ID完整映射、全部区间覆盖/排除/E/选版/DO差集，预生成双核，确切块数；未决逐项阻断 | 新版本发布manifest/原文bundle/来源和预期候选，`utils/`离线builder及新单测；不改旧图/pins | 离线映射不需；期望候选与原路径复现需自有PG | 2–3轮 |
| S2 目录采集与比较 | Craw/Clogical及精确N/U/D/E算法；新旧对象、隐式对象、角色/ACL/外部前置变异均拒绝；期望独立封存 | 新正式包catalog/identity/manifest模块、utils诊断入口、新单测/PG测试、tests README | 需要，参考两实例顺序独占，不共用其它会话PG | 2–3轮 |
| S3 单根块执行及重放 | 原锁/准入、固定发送原文、取消/原错/根失败路径、自有receipt和无写重放闭合；旧入口不变 | 新正式包executor/receipt、薄CLI编排、新单测/PG测试、相关README | 需要，自有独占PG | 2轮 |
| S4 裁定边界验收 | 13生成物、45控制、12冲突选版、扩展、5原DCL、39依赖逐项有证据；DO/guard邻接及通配全集闭合 | 新版本签发清单、必要边界验收模块和专属测试；不改原SQL/writers/F0历史 | 需要，独占；复杂边界可分批复用自有集群但每例重建前沿 | 2–3轮 |
| S5 三项正式验收 | 干净提交读回、精确重放、中段失败及额外错目录/错ACL/零写尝试均通过；独立核快照与原始日志 | 新集成验收文件、独立版本证据/摘要、tests README；仅证据齐备更新新manifest flags | 必须；成功实例与失败新实例分开 | 1–2轮 |
| S6 init集成与业务前沿 | workspace_migrations新插件走正式入口，重复init通过原准入；43项E2E去诊断夹具且144/3/43/writer不变量保持 | 新Q60插件/注册点、新正式夹具与相关E2E、根/开发/测试职责内README | 必须；重新完整验收实际插件路径 | 1–2轮 |

新正式安装模块建议归 `dayu/investment/storage/q60_formal/` 的新增原文安装子包，
数据采集/目录比较/事务执行/插件编排职责分开；辅助调查仅在utils，生产模块不import tests或utils。
具体模块文件清单在各切片开始前冻结，避免God executor或兼容facade。
若既有F0扩展契约不够，S3/S6须停在明确接口缺口并另排契约切片；不改F0历史或绕过准入。
`o20_profile_schema`、`human_session`相关及 `test_b0_preal_install_draft.py` 均不在本计划直接写集，
需要组合验收时消费其既有接口；若必须改动，先转交其所有者形成明确交付。

## 10. 既有产物与唯一真源

v1–v6 dependency-closed观察报告、runtime-obligations各版本、旧图/pins及正文所有报告原样封存。
旧报告PASS仍只表示其本来测试命题，不能回填新策略通过；两个v6版本空间不得混用。
`q60_body_*`、`q60_pl_*`及其测试保留更强口径的旁证身份，默认拒绝也不被全局改成通过。

新安装权威只有一个签发的 `original-bytes-install` manifest入口：其引用原字节、块/映射、
期望目录/E/排除/裁定和证据。旧图仅以固定摘要被引用为coverage来源，不能与新manifest并列决定调度。
receipt绑定该manifest摘要；策略版本是显式枚举，生产入口不自动回退旧handler，也不按某个body模块的accepted选择安装路径。
辅助强验证器可另跑并报告更强结论，不可改变正式安装是否执行或替新包倒签来源。

## 11. 待owner裁定与实施时闭合项

执行粒度、三项验收定义和目录差量算法由本设计提出，不再重复索要已给出的策略/六A授权。
本设计交付无需新增owner裁定；以下会在真正纳入发布闭包时形成具体裁定输入，当前继续阻断相关块：

1. 四组冲突的后继若被最终消费者实质要求，须按既有A逐组说明必要性并单独签发；基线优先不能自动批准后继。
   特别是涉及原writer替换，与原writer字节不变冲突时必须保留阻断。
2. 确认无提供方的对象维持E；若要转为Q60安装资产，按A单独签发来源/写集。
3. 原文中发现不可事务副作用、额外旧表权限变更，或现有F0/M3准入无法接纳的新契约，超出现有裁定范围时
   提交精确before/after及理由；未发现前不泛泛增加授权门。

扩展具体包/版本/成员、外部角色交付、DO逐项差集和全部最终对象清单是S1/S2必须补齐的技术交付，
不是本设计已完成的实库事实。当前仍无干净安装、精确重放、中段失败三项新策略PASS证据，故两个许可字段保持false。
