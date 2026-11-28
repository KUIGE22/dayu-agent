# I0-2：无扩展闭域语义证明与49项逐类放行域

2026-11-26，任务22。新模块已把原来恒拒绝的 I0 辅助桥推进到可给出闭域 `accepted=True` 的语义复核：**49项中5项原文通过该模块，44项拒绝**。五项通过有真实 PG16.14 的原字节 CREATE、分析/重写、独立赋值桥、完整节点映射、目录/权限检查及回滚证据；不是仅离线形态判断。

**这5项是正文语义可放行域，不是已经正式安装5项。** 分派、pins、audit、runtime-obligations、v1–v6 均未改变，默认拒绝保留；现有安装入口实际新增放行数仍为0。未启动v7或完整安装集。

## 按类别的放行域

下表是能力类别，存在交集，不能把各行计数相加。末尾49项表互斥且总数精确。

| 类别 | 已证/未证与准确边界 | 对49项的影响 |
|---|---|---|
| 标量 | **已证闭域**：无关系、无调用的单目标 SELECT；非空 int4 常量、显式类型的位置参数；内置 bool/int2/int4/int8 同型及 int4→int8。无排序、junk、typmod、collation、额外 GUC。显式 JSONB 字面量另见下一行。其它标量拒绝。 | 集合中没有整数/布尔闭域正例；不能因返回 bool/text/uuid 等是标量就放行。5项 JSONB 属于标量分支。 |
| unknown / 显式 JSONB 字面量 | **仅显式字符串字面量 `::jsonb` / `::pg_catalog.jsonb` 已证**：原分析已成 type3802 CONST，认证 jsonb_in3806，原/重写与桥源 Datum 全字段相同，返回赋值为3802同型 VAR。**一般 unknown 未证**，不以 INSERT 的 contextual typing 替代函数规则。 | 可通过 `a083:s0003`、`a086:s0003`、`a097:s0003`、`a110:s0001`、`a113:s0003`。它们均无输入、仅固定 JSONB 字面量、原配置恰为 `pg_catalog,pg_temp`，原 IMMUTABLE 被读回核验。 |
| 数组 | **已证内置 bool/int2/int4/int8 数组位置参数同型，以及 int4[]→int8[]**；原生 ARRAYEXPR 与元素481转换逐字段闭合，覆盖多维值。**用户元素、域数组、一般数组转换、参数声明中的多维/有界 raw TypeName 未证**。 | 49项没有支持域内的数组返回。5项头部含数组输入：`a118:s0002`、`a071:s0001`、`a034:s0001`、`a057:s0006`、`a053:s0001`；含用户复合元素/其它未证节点，全部继续拒绝。 |
| 域 | **未证，拒绝：无扩展路线下不可证**。真实 bigint 域探针取得 CoerceToDomain+481，不能由此证明约束、域输入回调、域数组/复合或运行时值合法性。 | 不凭用户类型名字断言其为已认证域/复合。任何非 bootstrap 类型均不进入分析；不会解锁其它44项。 |
| 复合 / RECORD | **未证，拒绝：无扩展路线下不可证**。真实两列复合函数成功，单复合列 naive INSERT 同 SELECT 报42601；显式 ROW 包装能过不等于原 ABI 等价。 | 8项 `record` 都是 TABLE；另有 `a118:s0002`、`a132:s0025` 返回声明为应用类型。头部使用应用类型的31项均不因目录存在而获准。 |
| SETOF / TABLE | **未证，拒绝：无扩展路线下不可证**。已实证单列 SETOF 与双列 TABLE 的原分析/重写和错返回42P13；集合、OUT列/丢弃列及描述未降格为标量。 | 8项 TABLE：`a090:s0003`、`a071:s0001`、`a105:s0007`、`a035:s0001`、`a041:s0005`、`a052:s0004`、`a057:s0006`、`a050:s0003` 全部拒绝。 |
| 多态 | **未证，拒绝：无扩展路线下不可证**。真实 anyelement 正文调用缺失函数仍 CREATE 成功、仅一对 utility 树，正文缺树必须拒绝。 | 无已认证的多态具体化路径；其它44项中的普通/多态调用均不获准。不把 builtin 名称当作调用点证明。 |
| typmod / collation | **只允许 typmod=-1、collation=0**。其它 **未证，拒绝：无扩展路线下不可证**。真实 varchar(3) 函数返回路径不含669，varchar(3) INSERT 桥含669，表列长度会增加函数声明本不执行的转换。 | 头部显式 typmods 涉及21项，全部仍拒绝；具体ID见逐项表与源原文。JSONB五项没有此差异。 |
| 关系 / 一般重写 / RLS / 用户调用 | **未证，拒绝：无扩展路线下不可证**。原 Query 无 RTE、rewrite 全字段不变是准入条件；只支持桥自有 INSERT 的精确两个RTE及权限位图。 | 其余44项按首个源门禁阻断精确分为：23 FuncCall、14不支持的SELECT字段（FROM/CTE/VALUES等）、3 A_Expr、1 InsertStmt、1 BooleanTest、1多列目标、1 SubLink。 |

这里的“无扩展路线下不可证”指**本次冻结接口与已实现支持域内没有闭合证明，因此本任务保留拒绝、不继续实现该类别**；不是对所有可能的无扩展算法作数学不可能性断言。当前仍有无扩展可继续研究的方向，本任务没有引入/建议安装扩展作为默认后路。

## 同源等价依据与真实反例

- 固定版本 [functions.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/executor/functions.c) 的 scalar/base-type 分支要求一个非 junk 目标，调用 `coerce_fn_result_column(...,rettype,-1,...)`；该函数调用 `coerce_to_target_type`，使用 assignment、implicit-cast、location=-1。
- [parse_target.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/parse_target.c) 的 `transformAssignedExpr` 使用相同转换上下文；本桥辅助列的 typmod=-1、collation=0，来源是相同 SELECT/相同参数类型。单型 JSONB 无新增返回转换；int4→int8 及数组元素必须精确为481、输入23、输出20、format2、location-1；其它转换即使原生能过也拒绝。
- 数组路径对应 [parse_coerce.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/parse_coerce.c) 的元素递归转换。原 ARRAYEXPR 含 multidims、元素类型、全部元素；桥验证 ARRAYCOERCEEXPR 的源 VAR/元素 CASETESTEXPR/481。多维**值**按同一元素转换规则；运行时不规则数组形状会报错，本任务不执行正文、不证明值层运行成功。
- unknown 的直接反例：`RETURNS bigint AS $$SELECT '1'$$` 报42P13，`PREPARE ... INSERT INTO bigint_target SELECT '1'` 却成功并取得 type20 CONST。因此一般未知字符串不等价。五个原函数显式 JSONB cast 在原分析中已经完成，独立桥的源 CONST 与原源全字段相等，排除此上下文差异。
- 域/复合/SETOF/TABLE/typmod/多态各自有真实正例与对抗反例；普通 owner 的 SECURITY DEFINER、同名/函数名限定参数、参数域、声明多维数组与有效 RLS 身份也分别取证。`original.x` 在原函数可解析，直接 PREPARE 同正文42P01；只接受 `$n`，不改写名字。
- `PREPARE pc(b.d)` 的参数 OID 保留域身份；`PREPARE pc(integer[][])` 的参数 OID 却折叠为1007。两者都只是行为取证，不擅自升级为本模块支持域。
- View 原分析引用 view，重写出现底表；非 superuser 且有 SELECT 权限的身份下 RLS 标志为 true。当前不证明一般 policy/rule 展开，与无关系域严格分开；并未以 postgres 绕过 RLS 的结果背书。

## 完整字段、传输与源位置

新增 `utils/q60_body_pg_analysis_2.py`，消费冻结 `capture_statement`/`StatementCapture`，返回冻结 `BodyAnalysisResult`；未改两个冻结模块。`parse_complete_tree` 不接受未知标签/字段、重复字段、缺失字段、布尔冒充整数、未知枚举、截断/尾随、NUL、超深/超限。通用 Query 所有字段有上下文判定，不能解析的形态明确拒绝；RTE只允许辅助表与源子查询两种，逐字段核relid/列号/层级/类型/权限bitmap及owner。

实库发现的传输根因有两层，直接证据而非推测：

1. [print.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/nodes/print.c) 的 pretty formatter 按78字节硬换行，可以把 Datum 字节101拆为行末1、下一行01；不能把两段当合法新字节，也不能启发式拼接。新桥在命令内临时 `debug_pretty_print=off`，成功/原生错误均恢复精确入口值。非 pretty 的绑定树字段/短标识符及 byte Datum 不会发生该数字硬切断。
2. utility 内 AS 原文可含长串、转义换行、JSON 内引号/方括号。按 [outfuncs.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/nodes/outfuncs.c) 的 outToken、raw节点逐字段 schema 和上述非 pretty formatter 构造**源原文的正向序列化模型**，与原始 utility 及其 rewrite 两条 NoticeResponse **逐字节相等**才消费；未知字段/模型差异拒绝。真实原始诊断仍原样保存在 TreeEvidence，不把模型树伪装成 PG 原函数返回检查后树。正文 Query/返回转换树则直接完整解析原生诊断。

`checked_complete_trees` 要求同backend、同顶层xid、同命令SHA，严格两对消息的顺序/数量及00000状态；旧词法信封不被修改或弱化。独立重建 raw AST 的完整节点清单，和调用方 expected_nodes 精确同序比对；每个节点都有UTF8半开区间和 parse/rewrite/assignment 的真实结构路径。消去到 CONST 的显式 cast 和其 TypeName/String 子节点明确映射到 CONST/type3802。扫描器字符位置与PG AST字节位置另作线性换算，覆盖中文注释、负整数和嵌套数组。

本实现不需要 R1 改名影子。原始 CREATE 的 validator 分析/重写是原证据；R4只是相同源的返回赋值证据，辅助身份始终独立。不会改名原函数、改固定正文、执行函数或 EXECUTE PREPARE，也不用优化计划。

## 可信目录、权限与差量

- 入口要求已经持有同一原根事务、独占连接、原锁和经过上游认证的安装环境；核 PG160014、backend/xid、current_user/owner、search_path/可见schema、row_security、check_function_bodies=on及精确proconfig。原锁与F0/schema前置验后仍由原有调用方承担，本模块没有签发F0安装receipt。
- 当前正文域**没有用户对象依赖**。输入/返回/源节点仅准固定 bootstrap 类型；SQL语言14/validator2248、JSONB输入3806、转换481及pg_catalog11的身份/目录行/权限逐项认证。任何非空用户前驱列表都拒绝，`installed=True` 和 receipt SHA 字符串不能自行证明对象来源。空前驱前沿必须为 `sha256(b"[]")`。真实非空前驱图、用户类型/callee/关系的认证仍未实现，不在5项通过结论内。
- 原函数自己的 namespace 来自原 CREATE/header 与上游冻结环境；本模块核同名schema的USAGE与CREATE（分别核，不使用“任一权限即可”的逗号合并判定）、TEMP权限、原CREATE之后精确namespace依赖及前后目录不漂移。**这不能替代调用方已有的schema/F0前驱receipt**；5项结论是在可信schema前置下的正文支持域，不声称已证明真实安装环境中这些前置已完成。
- 所有源均先做无数据库raw准入，用户类型、语言/默认参数/额外属性等可能触发未信任分析期代码的情况在DDL前拒绝。活动event trigger、缺省ACL、非plpgsql扩展及preload配置不进入域。没有把仅server_version_num当作恶意superuser/替换二进制下的完整供应链认证；受信PG16.14部署是前提。
- 原 CREATE 后核 pg_proc 全目录行及所有新增依赖（包括subid，不能把异常子对象边藏在排除投影里），预期只有namespace本地边，以及非pinned普通owner共享边。现有目录去除**准确的自有新函数行/边**后必须与前像完全相同；PREPARE阶段十六目录必须零新增。
- 十六目录：pg_namespace、pg_proc、pg_class、pg_attribute、pg_type、pg_depend、pg_shdepend、pg_roles、pg_auth_members、pg_policy、pg_rewrite、pg_constraint、pg_extension、pg_default_acl、pg_event_trigger、pg_language。按全部行规范排序做SHA256；角色投影用pg_roles，不读取密码。额外表写与额外function subid依赖均有对抗注入。
- 无论成功或PG原生错误，原CREATE/自有TEMP表均回滚；准备语句在finally显式DEALLOCATE；回滚后十六目录逐项摘要完全相同，GUC精确恢复。OID分配计数、既有恶意本地LOAD/hook、外部副作用及任意断连不是本报告宣称可由事务回滚的内容。

## 49项原文逐项结果

通过集合已在真实 PG16.14 用以下每份原始字节、原SHA、原 IMMUTABLE、原search_path逐个取证；其余44项只读重放与源准入，无执行其CREATE/前驱。来源重放沿用 v6 not_run_after_stop_units、body-order与install-order的 `_unit_source`，与原 I0 表中的49份摘要逐一一致。

| ID | 声明返回 | 新模块正文结论及首个源阻断 | 原文 SHA256 |
|---|---|---|---|
| a073:s0004 | `pg_catalog.jsonb` | 拒绝：关系/重写/RLS 或多语句未证 | `0d9a29466315756ae8097017afb3ecd1deef663c6324ab38261c6311b3eec7fa` |
| a075:s0015 | `pg_catalog.void` | 拒绝：未证 SQL 语句 InsertStmt | `1a6c4dc921e423cba58dc9c13a1070833725a4baab8d790cacf0b0cc0a64401e` |
| a083:s0003 | `pg_catalog.jsonb` | 可通过：JSONB 显式字面量闭域 | `189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb` |
| a085:s0001 | `pg_catalog.jsonb` | 拒绝：未证明源节点 FuncCall | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` |
| a086:s0003 | `pg_catalog.jsonb` | 可通过：JSONB 显式字面量闭域 | `b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71` |
| a090:s0003 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `914712911b3e1cb2dde41c60e5550161113956e8d20019fc7f4e733acb16adcc` |
| a097:s0003 | `pg_catalog.jsonb` | 可通过：JSONB 显式字面量闭域 | `dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130` |
| a101:s0002 | `pg_catalog.jsonb` | 拒绝：未证明源节点 A_Expr | `60d89ff874b3c777b1fdf53c2bcc24c06a19592214282063862828086c868185` |
| a105:s0003 | `pg_catalog.json` | 拒绝：未证明源节点 FuncCall | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` |
| a110:s0001 | `pg_catalog.jsonb` | 可通过：JSONB 显式字面量闭域 | `7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e` |
| a113:s0003 | `pg_catalog.jsonb` | 可通过：JSONB 显式字面量闭域 | `2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52` |
| a118:s0002 | `dayu_platform.shadow_projection_receipts` | 拒绝：关系/重写/RLS 或多语句未证 | `9b95079bbdd2c34f5d1a0b51c950a72bd88c03786a935a1c6dc5ec126fa55549` |
| a101:s0001 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` |
| a102:s0001 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` |
| a073:s0001 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` |
| a027:s0002 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` |
| a068:s0011 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` |
| a071:s0001 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `bba246a24728c2f432647f7546c0da8c38ceb147832838c6f63637760f53a4cc` |
| a072:s0005 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` |
| a078:s0003 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` |
| a105:s0005 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` |
| a106:s0001 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` |
| a112:s0011 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` |
| a140:s0003 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` |
| a105:s0004 | `pg_catalog.uuid` | 拒绝：未证明源节点 FuncCall | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` |
| a105:s0006 | `pg_catalog.bool` | 拒绝：未证明源节点 BooleanTest | `69f08251dd86e85accdbd0cfdc6444bb60f0edeed4b3577372784fca1453ffd9` |
| a132:s0025 | `dayu_platform.ledger_integrity_incident_verifier_receipts` | 拒绝：关系/重写/RLS 或多语句未证 | `27130df973f2714fc2d7aa644bfbe4b1d6ba980c37191cd4a158c0298926ba62` |
| a105:s0007 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `772186575b35b2085f3a537fe56c19a9af2d1226fb90e8df92cc318b8dfa4086` |
| a034:s0001 | `pg_catalog.bytea` | 拒绝：关系/重写/RLS 或多语句未证 | `65f06350c787865914d1c95d8d61ea8051fb9d7b2e95e721d54105597a98a4fb` |
| a035:s0001 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `78bb88d017dbe91c1d16832a3a8cd684b13311d2a4dfb85a7c2f2b937763a0c9` |
| a041:s0005 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `69c1c6e56be1ffc96e449cb8db0c88e9b395b0761967842faa1ef520560fc8ba` |
| a044:s0003 | `pg_catalog.json` | 拒绝：未证明源节点 FuncCall | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` |
| a047:s0001 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` |
| a047:s0002 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` |
| a047:s0003 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` |
| a047:s0004 | `pg_catalog.json` | 拒绝：未证明源节点 FuncCall | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` |
| a052:s0004 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `24c5009b0628365c232d668f479e8c4f1853429dc8121951c3ccb1ba5a372ae6` |
| a059:s0001 | `pg_catalog.jsonb` | 拒绝：未证明源节点 FuncCall | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` |
| a057:s0006 | `pg_catalog.record` | 拒绝：多列返回描述不在标量闭域 | `67099249b3bd1ea1ddb4ceef5ee2406c718cf0403795810428e4866b4fc150bb` |
| a059:s0002 | `pg_catalog.jsonb` | 拒绝：未证明源节点 A_Expr | `baf6bbf8f8173d3c6847f6e28e5eafe93d935dfcf5b650f2a12de723dfdbb415` |
| a053:s0001 | `pg_catalog.bytea` | 拒绝：关系/重写/RLS 或多语句未证 | `d00ddefb0c5708a3241b099a78c3c54e8989adaba154fa7cd77d6130ac0b2df6` |
| a057:s0003 | `pg_catalog.jsonb` | 拒绝：关系/重写/RLS 或多语句未证 | `4e5b2634811fb83b3d5df4d15ff13d92a648c1f542a3bf09f4aa46e39c7a017a` |
| a059:s0004 | `pg_catalog.bpchar` | 拒绝：未证明源节点 FuncCall | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` |
| a061:s0004 | `pg_catalog.json` | 拒绝：关系/重写/RLS 或多语句未证 | `cdaf61685077f4f1f9a21d040ee7d779a872e043252edd0458a3df3b6f28a7b4` |
| a061:s0005 | `pg_catalog.text` | 拒绝：未证明源节点 A_Expr | `e41ee8f16e8d7a9e6d8e70868207e6b34ae7b22c0f5477143e60c05ed02c191b` |
| a050:s0003 | `pg_catalog.record` | 拒绝：关系/重写/RLS 或多语句未证 | `9c18618e1a30265d0f9ab383b14dee70f5e0c3909f3693d05587b6335daac2a3` |
| a123:s0011 | `pg_catalog.bytea` | 拒绝：未证明源节点 FuncCall | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` |
| a123:s0013 | `pg_catalog.bool` | 拒绝：未证明源节点 SubLink | `5ba816f08e9a2df60d14423212ca90fcf6797ccf466a044024b4cc906565e802` |
| a127:s0009 | `pg_catalog.uuid` | 拒绝：未证明源节点 FuncCall | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` |

21项头部含显式typmods：`a075:s0015`、`a101:s0001`、`a102:s0001`、`a073:s0001`、`a027:s0002`、`a068:s0011`、`a071:s0001`、`a072:s0005`、`a078:s0003`、`a105:s0005`、`a106:s0001`、`a112:s0011`、`a140:s0003`、`a132:s0025`、`a105:s0007`、`a047:s0001`、`a047:s0002`、`a047:s0003`、`a059:s0004`、`a123:s0011`、`a123:s0013`。这是源语法计数，不把声明typmod误认为函数运行时一定强制长度。

## 验证与留存

最终 **142 passed in 43.88s**（两份新测试）；目标三文件 pyright **0 errors / 0 warnings / 0 informations**。
覆盖率：新模块 **726/734行，98.91%**（pytest-cov 显示99%，8行未覆盖）；超过80%目标。
测试有项目既存 pytest-asyncio 配置弃用提示，不影响通过结果。

仅运行两份新测试，没有运行全仓/完整安装集。测试均自行创建 `postgres:16.14-bookworm --network none` 容器，无宿主数据挂载、无发布数据库端口；本机独占中继仅把libpq字节送入 `docker exec` 的容器loopback。finally 删除容器及其匿名卷。开发用自有容器同样清理，不触碰其它容器。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task22/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_pg_analysis_2.py tests/integration/investment/test_b0_q60_body_pg_analysis_2.py -q --override-ini addopts='' --cov=utils.q60_body_pg_analysis_2 --cov-report=term-missing --cov-report=json:workspace/tmp/q60-task22/coverage.json
pyright utils/q60_body_pg_analysis_2.py tests/cli/workspace_migrations/test_q60_body_pg_analysis_2.py tests/integration/investment/test_b0_q60_body_pg_analysis_2.py
```

新增两份测试、新模块与本报告；只在 tests/README.md 加入本模块的运行方法和边界。临时脚本/开发诊断/分区/测试及覆盖率回执在 `workspace/tmp/q60-task22/`。冻结模块及已有计划文档摘要复核见该目录 `final-verification.json`；不将其它会话的磁盘变更计作本任务改动。

未覆盖且保持阻断：一般用户前驱receipt认证、任意关系/重写/RLS及全部复合/集合描述、通用多态/unknown/域/typmod、真实断网/取消注入、并发复用与外部hook供应链。未进行独立代码审查，不声明整个I0或B1–B5已收口；本次交付的是明确可审查的5项正文域与44项精确拒绝。
