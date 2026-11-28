# Q60 PL/pgSQL 函数体完整语义规格

日期：2026-11-26；任务19。采用用户已裁定的**无新增扩展路线**；本文件是实施与验收规格，不是验后器实现或安装放行回执。本次新增放行 **0**，未运行 v7、完整安装集或任何原业务函数。

## 1. 结论、来源与计数口径

动机成立：PG 的 PL validator 不会准备全部嵌入 SQL，离线 AST 也缺真实目录描述；只补关键字、调用存在性或 SQL 桥不能完成561项。原 B4 的403项把标量 SQL、行描述、异常及循环放在一起，原 B5 又按离线解析成败切分，不能准确对应实施边界。建议拆为六个互斥能力批次，并把目录行描述作为公共能力前置。

集合逐项重放 `docs/plans/q60-formal-20261125/dependency-closed-run-v6.json` 的 `not_run_after_stop_units`，沿原 install-order/body-order 与 `_unit_source` 取 CREATE FUNCTION；与任务14的610项原文字节逐项一致，再取 PL 的561项。**561 = B1 85 + B4 403 + B5 71 + existing 2**，不能遗漏 `a000:s1611`、`a000:s1616`。B5=46离线失败∪28触发器，交集3；非触发器离线失败43项。

本地依赖 `pglast==6.17`，其 `get_postgresql_version()` 为 **(16,1)**；这是 PG16 系解析前端，不能冒称与16.14后端完全同版。`utils/q60_pg16_ast.py` 只保证主版本；`utils/q60_post_create.py` 当前 PL 路径仍是 token/目录候选核对加极窄标量语法门槛，不是完整过程 AST 或绑定器。本次不改这些模块。

原文直接调用 `parse_plpgsql_json`：**515成功、46失败**，首错全部复现为目录行字段目标未知。为盘点46项的**过程语句种类**，临时分析脚本仅在副本中，将报错的 `row.field` 等长投影为 `row` 加空格，保留换行、声明、语句边界和控制结构；逐次保留原字段、偏移及投影摘要。涉及同一字段的表达式引用也会投影，故副本不能用于表达式/字段绑定。没有修改原文、把%ROWTYPE改成RECORD、构造同名假类型或将投影结果提交生产验后。

统计中的过程语句类来自515份原 AST + 46份结构投影，目标与表达式真源始终是原字节；原文错误、所有投影、每函数特征、批次及完整id集合均在 `/tmp/q60_task19/`。**该方法只确定语句种类的工作量；46项原文的完整目录感知 AST 仍须实现，不能报告561项已原生解析/语义通过。** PL datum/字段节点数会受离线类型占位与投影影响，另列原始输出，绝不作为真实RECORD使用或字段依赖计数。

以下计数为命中函数数，可重叠。代表id按原集合顺序；零命中类不因此自动获得支持。`SELECT INTO` 是 PL_stmt_execsql 的 into/strict 属性，不是 SQL 建表 SELECT INTO；SQL CASE 与过程 CASE 分开。

## 2. 节点清单总表

| 节点/形态 | 函数数 | B1/B4/B5/existing | 代表id |
|---|---:|---|---|
| 过程块 | 561 | 85/403/71/2 | a071:s0002, a075:s0001 |
| DECLARE | 467 | 21/386/60/0 | a075:s0001, a075:s0018 |
| 赋值 | 248 | 18/175/55/0 | a075:s0001, a075:s0018 |
| IF | 501 | 40/396/63/2 | a071:s0002, a075:s0001 |
| ELSIF | 29 | 2/17/10/0 | a075:s0001, a114:s0010 |
| 过程CASE | 25 | 3/22/0/0 | a000:s0913, a000:s1418 |
| CASE token（含SQL） | 56 | 3/40/13/0 | a109:s0001, a136:s0001 |
| WHILE | 3 | 0/3/0/0 | a000:s1681, a000:s1671 |
| 整数FOR | 12 | 0/8/4/0 | a000:s1561, a000:s1566 |
| 查询FOR | 80 | 0/71/9/0 | a149:s0001, a149:s0004 |
| FOREACH | 18 | 0/12/6/0 | a000:s1581, a000:s1586 |
| 普通LOOP | 0 | 0/0/0/0 | — |
| EXIT | 0 | 0/0/0/0 | — |
| CONTINUE | 3 | 0/2/1/0 | a149:s0005, a000:s0038 |
| PERFORM | 259 | 10/221/28/0 | a075:s0018, a086:s0013 |
| RAISE | 513 | 53/393/65/2 | a071:s0002, a075:s0001 |
| 静态SQL过程节点 | 119 | 0/76/43/0 | a075:s0008, a086:s0013 |
| SELECT命令（不含PERFORM/QUERY等） | 111 | 0/69/42/0 | a086:s0013, a097:s0013 |
| SELECT INTO非STRICT | 59 | 0/34/25/0 | a124:s0012, a149:s0001 |
| SELECT INTO STRICT | 87 | 0/57/30/0 | a086:s0013, a097:s0013 |
| INTO并集（含DML） | 116 | 0/74/42/0 | a086:s0013, a097:s0013 |
| INSERT语句（含CTE内） | 21 | 0/6/15/0 | a078:s0004, a068:s0013 |
| UPDATE语句 | 12 | 0/3/9/0 | a075:s0008, a073:s0006 |
| DELETE语句 | 0 | 0/0/0/0 | — |
| WITH开头静态命令 | 10 | 0/8/2/0 | a008:s0035, a136:s0002 |
| RETURN显式 | 494 | 84/351/57/2 | a071:s0002, a075:s0001 |
| RETURN合成 | 165 | 31/95/37/2 | a091:s0002, a101:s0008 |
| RETURN NEXT | 50 | 0/36/14/0 | a111:s0001, a111:s0002 |
| RETURN QUERY | 12 | 0/10/2/0 | a109:s0001, a030:s0001 |
| EXCEPTION块 | 124 | 28/70/24/2 | a101:s0008, a111:s0001 |
| GET DIAGNOSTICS/STACKED | 0 | 0/0/0/0 | — |
| FOUND原文引用 | 50 | 0/24/26/0 | a075:s0008, a075:s0018 |
| ROW_COUNT原文引用 | 0 | 0/0/0/0 | — |
| %TYPE | 0 | 0/0/0/0 | — |
| %ROWTYPE | 97 | 0/53/44/0 | a086:s0013, a097:s0013 |
| 局部RECORD显式声明 | 53 | 0/30/23/0 | a075:s0018, a149:s0001 |
| RECORD token | 54 | 0/31/23/0 | a075:s0018, a149:s0001 |
| CURSOR声明token | 0 | 0/0/0/0 | — |
| OPEN | 0 | 0/0/0/0 | — |
| FETCH/MOVE | 0 | 0/0/0/0 | — |
| CLOSE | 0 | 0/0/0/0 | — |
| 动态EXECUTE | 0 | 0/0/0/0 | — |
| CALL | 0 | 0/0/0/0 | — |
| ASSERT | 0 | 0/0/0/0 | — |

循环并集104；RETURN节点并集561（显式494、合成165可交叠）。触发器返回28、NEW/OLD/TG_*词法并集26沿已核原文分类；DELETE/MERGE、DDL/事务节点当前0。PL NULL空语句可能不序列化，源span覆盖需另验，不从JSON缺项宣称支持。

词法UPDATE为41，但真实UpdateStmt命中12；INSERT词法21，简单SQL命令头20，加上CTE内部后为21。`CASE token`56与过程CASE25口径不同，不能把56都实现成过程分支。`RECORD token`54而显式局部声明53；离线PLpgSQL_rec/recfield含占位和合成节点，不能用作真实行类型清单。

### 全部离线AST标签（诊断附表）

以下原始标签用于复核工具覆盖。数据结构类带†，属于离线表示，投影可能删去/改变其字段引用；其合计不是原文真实类型或字段总数。语句类用于上表结构盘点，仍不提供绑定。

| 标签 | 原文515中函数数 | 46结构副本中函数数 | 表示合计 |
|---|---:|---:|---:|
| PLpgSQL_case_when | 25 | 0 | 25 |
| PLpgSQL_condition | 103 | 21 | 124 |
| PLpgSQL_exception | 103 | 21 | 124 |
| PLpgSQL_exception_block | 103 | 21 | 124 |
| PLpgSQL_expr | 515 | 46 | 561 |
| PLpgSQL_function | 515 | 46 | 561 |
| PLpgSQL_if_elsif | 24 | 5 | 29 |
| PLpgSQL_raise_option | 473 | 40 | 513 |
| PLpgSQL_rec† | 134 | 40 | 174 |
| PLpgSQL_recfield† | 121 | 40 | 161 |
| PLpgSQL_row† | 127 | 30 | 157 |
| PLpgSQL_stmt_assign | 203 | 45 | 248 |
| PLpgSQL_stmt_block | 515 | 46 | 561 |
| PLpgSQL_stmt_case | 25 | 0 | 25 |
| PLpgSQL_stmt_execsql | 88 | 31 | 119 |
| PLpgSQL_stmt_exit | 3 | 0 | 3 |
| PLpgSQL_stmt_foreach_a | 12 | 6 | 18 |
| PLpgSQL_stmt_fori | 8 | 4 | 12 |
| PLpgSQL_stmt_fors | 74 | 6 | 80 |
| PLpgSQL_stmt_if | 461 | 40 | 501 |
| PLpgSQL_stmt_perform | 236 | 23 | 259 |
| PLpgSQL_stmt_raise | 473 | 40 | 513 |
| PLpgSQL_stmt_return | 515 | 46 | 561 |
| PLpgSQL_stmt_return_next | 36 | 14 | 50 |
| PLpgSQL_stmt_return_query | 10 | 2 | 12 |
| PLpgSQL_stmt_while | 3 | 0 | 3 |
| PLpgSQL_type† | 515 | 46 | 561 |
| PLpgSQL_var† | 515 | 46 | 561 |

## 3. “完整验证”的义务与分工

### 3.1 统一接受条件与证据类型

每个源节点都需覆盖凭证，含源hash、UTF-8字节span、过程节点路径、符号/控制流上下文、输入类型状态集合、SQL片段与参数映射、原分析/重写树、转换与调用目标、图前驱receipt及该步目录前沿。编译器合成RETURN、CASE临时变量、INTO目标row等必须标注合成来源；不能冒充用户语句或漏掉原文表达式。未识别节点、漏分支、未知类型/描述、截断或多余证据一律拒绝。

“完整”是安装期语法、类型、对象与控制流语义闭合，继承design.md的ABI、owner/ACL/proconfig、pg_depend/pg_shdepend、其它目录精确差量与失败整根回滚要求。它不等于所有业务输入均无除零、无空集或域值错误，也不等于算法正确。RAISE本身是合法流程，不能因为必然抛异常就判定为非法函数；反过来，不能把一个合法的运行时异常当作已获得类型/字段证据。

每个表达式结果记录 type OID、typmod、collation、域与数组元素/复合行描述；unknown/NULL和未赋形RECORD有专门状态，禁止填成通用text/万能record。值约束（STRICT行数、NOT NULL、域CHECK、I/O文本合法性、步长大于0）记录运行期语义与检查位置；确定的最小坏值可作真实PG负例，但不能泛化为“该源类型不支持”或用预跑业务正文证明所有输入安全。

### 3.2 节点规则表

| 节点/形态 | 自建过程分析必须完成 | PG原生分析/目录能提供什么；不能代替什么 |
|---|---|---|
| 函数/块/DECLARE | 建函数外层隐含标签、参数位置与名字、IN/OUT/INOUT、局部块、嵌套标签、别名、常量与NOT NULL；声明顺序及初始化表达式逐个检查；块每次进入重初始化 | PG编译过程语法与声明类型；目录确定类型身份；离线datum表不能还原完整词法作用域 |
| 变量遮蔽与列名冲突 | 每个引用确定最内层可见符号，标签限定和函数名限定参数；不能全局替换同名token。准确应用编译时 `plpgsql.variable_conflict`、函数内 `#variable_conflict` 指令，记录error/use_variable/use_column裁定 | SQL片段不能自行理解PL符号回调。先用SQL raw AST定位允许替换的数据值位置，再按PL规则消歧，参数化映射需保留类型和源位置；关系、列目标、函数名不替换。缺等价性规则就拒绝 |
| %TYPE/%ROWTYPE/显式复合 | 类型绑定到图内已创建且已验真的关系/列/类型；保留源身份、attnum/type/typmod/collation/dropped等TupleDesc；%TYPE的继承属性按PG规则，不能自动继承原列默认值/NOT NULL | PG编译和目录提供真实描述；图中有同名creator不是前驱receipt，不得用未来对象或假类型 |
| RECORD/行字段/数组目标 | RECORD描述由赋值/INTO/查询循环的结果传播；字段赋值先验证已有描述和字段；数组元素/切片核索引、维度、元素/切片类型与赋值规则。typed-null复合与未赋形record分开 | SQL分析给来源TupleDesc及数组/字段类型；不能自动给出过程合流、异常前缀、下一轮循环或未知触发器表的描述 |
| 默认值、赋值、条件表达式 | 每个表达式均分析，目标可写、常量保护、NOT NULL语义、赋值转换、typmod与域/数组约束；IF/WHILE/EXIT WHEN等使用PG的布尔转换语境，不能只查类型名等于boolean | 原生分析裁定SQL内部运算/调用/共同类型；PL外层赋值还有COERCION_PLPGSQL和I/O fallback，R4 assignment仅覆盖已证明等价子域 |
| IF/ELSIF/ELSE | 所有分支和条件都有绑定凭证，包括常量false分支；TRUE/FALSE/NULL控制边准确，合流保留每种类型形态；值上不可达不成为漏验依赖的借口 | PG可分析各条件/表达式，不能由优化后计划枚举全部分支 |
| 过程CASE | 区分简单/搜索CASE；简单CASE测试表达式只求值一次，临时变量类型及WHEN比较按PG规则；各分支与无ELSE的CASE_NOT_FOUND边；不与SQL CaseExpr混算 | PG负责比较/共同类型/转换，过程CFG负责分支及缺省异常边；离线生成 `__Case__Variable_*` 不得作为原文外部变量 |
| LOOP/WHILE/整数FOR | 标签栈、EXIT/CONTINUE目的地与WHEN条件；FOR隐含整数迭代变量作用域、REVERSE、上下界/BY求值与转换、零轮路径和步长异常；回边计算状态不动点 | PG负责各表达式的原生类型与转换；不能以跑一次循环替代所有迭代状态 |
| 查询FOR/FOREACH/游标FOR | 查询输出描述赋给目标；空查询/空数组仍保留零轮路径；FOREACH SLICE维度与目标形态；逐回边传播RECORD；游标FOR隐含游标生命周期、参数与描述 | 查询原/重写树给列绑定及返回描述；FOREACH数组表达式/SLICE约束需过程层；当前游标0不自动支持 |
| EXIT/CONTINUE、NULL | 目的地必须合法（CONTINUE只能loop，带标签EXIT可退出相应块）；正确传递Return/Raise/Break/Continue信号；NULL是显式空操作并保留span | validator可抓部分非法标签；JSON序列化可能省略NULL，生产覆盖不能因此留下源字节空洞 |
| PERFORM | 转为可丢弃结果的SQL语句语境，保留WITH、子查询及调用；有无行影响FOUND，任何返回列均不得成为未分析区 | 原生分析/重写整个查询；丢弃结果不等于忽略结果类型/依赖，也不能执行callee取证 |
| SELECT INTO [STRICT] | 抽出PL目标和STRICT后恢复同一条SQL语句，记录结果列到record/row/scalar目标映射；非STRICT首行/无行赋NULL，多余列/缺列行为按PG实际规则及extra_errors；STRICT零/多行异常；DML RETURNING多行有不同规则 | PG给目标列表及类型/关系依赖；不能把PL INTO当SQL建表，也不能擅自加LIMIT来“修复”。本次PG证明默认非STRICT可丢弃多余列，不能强造arity错误 |
| INSERT/UPDATE/DELETE（含WITH） | 目标列、赋值、RETURNING→INTO映射、FOUND与ROW_COUNT传递；写入与分析职责隔离；不执行源writer；DELETE当前0仍默认拒绝直到能力验收 | SQL原分析树+重写树核默认/生成列、rule/view/RLS等依赖；FOR UPDATE是锁子句，不是UpdateStmt；检查列权限和真实执行角色 |
| RAISE | 等级、格式字符串的%与%%、参数个数；USING各选项/表达式、重复选项/ERRCODE合法性、命名条件；无参数重抛仅允许有效handler上下文；异常边保留，不得吞错放行 | validator可检查格式参数等语法；USING表达式与参数调用仍常延迟；通知文本不作SQL解析，不把字符串内对象名当依赖 |
| EXCEPTION | 为可能抛错的每个过程前缀建立异常边；匹配handler顺序、SQLSTATE类别与OTHERS特殊排除、重抛和外层传播。数据库改动回滚到子事务入口，但局部变量及已赋形RECORD保留出错时状态；handler入口合流所有可能前缀，不是块入口/正常出口 | PG分析handler中SQL；过程层管理状态。SQLSTATE/SQLERRM与GET STACKED上下文有独立生命周期；单次正常运行不会覆盖这些状态 |
| FOUND/GET [STACKED] DIAGNOSTICS | FOUND初值false；SELECT INTO/PERFORM/DML/RETURN QUERY按行数更新，循环退出时更新而非每次迭代由循环体替代；普通赋值/GET DIAGNOSTICS不自动重置；ROW_COUNT指最近SQL处理行数，不和FOUND合并；STACKED只在活动handler有效 | PG编译识别诊断枚举/目标；目标转换、SQLSTATE与handler状态仍须过程层。当前GET DIAGNOSTICS/ROW_COUNT计数0，未来显式增加能力门槛 |
| RETURN标量/void/OUT | 标量表达式类型→声明ABI走PL转换；void/OUT不携带不合法表达式，OUT变量按词法和数据流取值；返回终止当前函数；非void无OUT的正常到达尾部为缺RETURN义务；void/OUT/集合的隐含结束按PG规则 | CREATE通常不验证实际返回表达式；本次text→int正例1可成功，x执行22P02；不能套SQL函数42P13检查冒充PL返回证据 |
| RETURN NEXT / RETURN QUERY | NEXT追加结果后继续执行；QUERY同样继续；最终RETURN终止。区分标量NEXT的PL转换、复合NEXT位置映射、多OUT行构造、QUERY结果描述的严格位置/类型要求、dropped列与NULL复合；每种状态逐列证明 | 查询原生分析给描述；QUERY的int8列不能因“可隐式转int4”就接受为int4列。不得用统一INSERT包装抹掉NEXT与QUERY差别 |
| 触发器NEW/OLD/TG_* | 28函数×全部131挂接上下文逐表/事件/时机/级别分析；ROW/STATEMENT、INSERT/DELETE缺失行、TG常量与表描述分别传播；安全拒绝分支与字段访问先后关系有证据；NEW/OLD返回ABI及挂接最终义务 | 图内真实表/trigger目录提供上下文；未来trigger只给待闭合义务，不提供当前已安装receipt。不能给全部触发器造统一RECORD；不得执行原触发器探字段 |
| 动态EXECUTE/utility/事务/CALL/未知节点 | 不在当前静态支持域；出现即拒绝；不得运行再观察或靠字符串扫描放行 | 当前均0；有限常量动态SQL需另行逐字符串和参数/对象域闭合设计，一般运行期拼对象名不可能由本规格背书 |

变量替换只允许数据值位置，标量赋值缺assignment cast可转I/O，单行结果与FOUND的规则见 [PG16基本语句](https://www.postgresql.org/docs/16/plpgsql-statements.html)。作用域与三种冲突策略见 [PG16实现说明](https://www.postgresql.org/docs/16/plpgsql-implementation.html)。集合返回继续执行、尾部RETURN与异常状态见 [PG16控制结构](https://www.postgresql.org/docs/16/plpgsql-control-structures.html)。

### 3.3 控制流及TupleDesc数据流的可实现规格

1. AST、词法符号表、CFG分离。先做全源节点覆盖，再逐SQL片段分析；CFG边携带normal/true/false/null/exception/return/break/continue标签，异常有SQLSTATE可能集合和活动handler栈。
2. 状态按声明身份（块id+声明span），不能按变量名索引。每变量含固定声明类型、是否已赋形、可能TupleDesc有限集合、typed-null/可能NULL、常量/可写性；FOUND、最近SQL行数及handler诊断单独建域。NULL不等于未知描述。
3. 合流取所有可能状态的并集，禁止只留最后一个/共同字段交集。记录 `{(i int4),(j int4)}` 时读取r.i必须处理每个描述；无前置判定证明的缺字段分支拒绝。不能用“另一个分支没跑”消去它。
4. 各表达式在所有输入类型状态下绑定。条件细化只允许已实现且与PG同源对拍的规则；触发器TG_OP/TG_RELID等有限上下文可分裂，任意SQL值条件不能凭直觉裁剪。即使不可达，源中表达式依赖仍不能被优化删除后漏检。
5. 循环回边迭代到有限类型状态不动点，包括零次路径、EXIT与CONTINUE。分析资源上限到达就拒绝/报告未闭合，不能widen成万能record后通过。无限新描述/递归形态拒绝；预算与上限要显式契约，不能散落魔法数字。
6. 异常从每个可能抛错前缀进入，保留局部变量与描述，撤销数据库写影响；handler自身异常进外层。块声明初始化的错误、handler局部声明重新初始化与异常栈需按PG执行边界建模，不能把所有错误都发给本块handler。
7. 检查所有可能正常退出的RETURN规则；RETURN NEXT/QUERY不是终止边。不能一般性证明任意PL程序会终止；本规格承诺的是控制转移和有限类型分析闭合，不是算法全终止。若后续接受契约要求总终止性，只能接纳有已证明界限的子域，未知循环继续拒绝，不能偷换成“实测跑完”。
8. 跨函数调用点保留选中OID、完整签名及参数/返回转换；递归组仅按原图SCC整体待验、逐成员闭合。不得执行callee去推断类型/字段或把返回record任意指定成调用方期望描述。

### 3.4 无扩展原生oracle的可行边界

无扩展首选仍是“自建过程结构/状态分析 + PG分析嵌入SQL”，不重写简化重载器。每个片段先证明PL到SQL参数映射等价，再以精确角色/proconfig/命名空间/前驱环境进行PREPARE等原生分析，取得**未优化原分析树与重写树**。数据参数用已知类型占位，不代入真实业务值。不能使用EXPLAIN或EXECUTE作为全节点证据，PREPARE目录也不足以代替树。

R4有类型目标 `PREPARE INSERT ... SELECT $1` 可为已证明等价的assignment子域提供转换：本次integer→bigint日志出现funcid 481，helper行数0。然而相同桥的text→integer报42804，而PL赋值 `'1'::text`→integer执行成功。因此**R4不是PL转换通用oracle**。依据固定16.14的 [pl_exec.c get_cast_hashentry/exec_cast_value](https://github.com/postgres/postgres/blob/REL_16_14/src/pl/plpgsql/src/pl_exec.c)，PL使用COERCION_PLPGSQL，并有UNKNOWN/RECORD/I/O回退及typmod处理。后续需逐类证明对应规则、输入输出函数绑定与域/数组/复合行为；不能把显式 `::目标类型` 当等价转换，不能因为SQL桥拒绝就错误断言原PL类型非法。未证转换保持拒绝，不能省略其转换证据。

复合/整行、RETURN QUERY的严格描述、OUT、多态、record字段与触发器环境都不因标量R4成功自动获得支持。PL RETURN不套另一路I0的SQL函数返回规则；只在其公共原生分析协议验收后消费经过验证的SQL证据，本任务不改其文件或推测i0-report结论。

debug_print_parse/rewritten是有限取证入口，生产协议必须绑定backend/会话/根事务/序号/源hash/span/参数映射/类型状态/角色/GUC/目录前沿；校验树数量、终止标志、完整长度、全部节点与无混流，错误按上下文传播。缺一棵树、截断、重复、错会话、错状态均拒绝。原生分析可能运行类型输入或重写/扩展回调，先限定可信类型/函数/扩展与规划副作用，不得通过触发不受控代码换取证据。helper目录差量独立登记并回滚，不能出现在安装receipt中。

## 4. 验收向量矩阵：59组

47组节点向量 + 12组环境/证据向量，每组均有正例及一个必须拒绝的语义变异。完整 `args/returns/call/positive_body/single_mutation_negative_body` 在 `/tmp/q60_task19/semantic-vectors.json`，可直接拼成CREATE FUNCTION后落为单例真实PG测试；公共夹具见各 `.sql` 文件。下表只缩写正文，JSON为精确真源。

**分清两个判据**：生产完整验后器应拒绝的是语法/类型/名称/字段/上下文/证据非法变异；真实PG还有值约束、行数和运行时转换负例。现有 `/tmp/q60_task19/vectors.json` 的47对已在PG运行，它们是差分见证；其中9对的纯值/行数负例在语义矩阵改成未绑定调用/缺列，保证“必须拒绝”不错误否定合法PL类型转换。其原负例、SQLSTATE和`semantic_mutant_is_same_as_executed`均保留，**不声称这9个替换变异已独立运行，也不声称不存在的生产验后器已经拒绝59组**。环境12组是后续落测设计，未运行。

节点0命中类（DELETE、%TYPE、GET DIAGNOSTICS、游标、动态等）的正例用于PG规则/未来模块对拍；当前生产分派仍须拒绝未实现类别。动态正例为静态返回，负例只插入EXECUTE，要求当前支持域门槛拒绝。

| 向量id | 节点 | 正例正文 | 单点负变异正文（必须拒绝） | 原PG负见证SQLSTATE |
|---|---|---|---|---|
| decl | 声明 | `DECLARE v integer; BEGIN RETURN 1; END` | `DECLARE v q.no_type; BEGIN RETURN 1; END` | 42704 |
| default | 默认表达式 | `DECLARE v integer:=q.pick(1); BEGIN RETURN v; END` | `DECLARE v integer:=q.no_call(1); BEGIN RETURN v; END` | 42883 |
| constant | 常量目标 | `DECLARE v integer:=1; BEGIN v:=2; RETURN v; END` | `DECLARE v CONSTANT integer:=1; BEGIN v:=2; RETURN v; END` | 22005 |
| notnull | 非空目标 | `DECLARE v integer NOT NULL:=1; BEGIN v:=2; RETURN v; END` | `DECLARE v integer NOT NULL:=1; BEGIN v:=q.no_call(); RETURN v; END` | 22004（原值见证） |
| alias | 参数别名 | `DECLARE v ALIAS FOR $1; BEGIN RETURN v; END` | `DECLARE v ALIAS FOR $2; BEGIN RETURN v; END` | 42704 |
| scope | 块作用域 | `DECLARE v integer:=1; BEGIN RETURN v; END` | `BEGIN DECLARE v integer:=1; BEGIN NULL; END; RETURN v; END` | 42703 |
| label | 标签及遮蔽 | `<<outerb>> DECLARE v integer:=3; BEGIN DECLARE v integer:=7; BEGIN RETURN outerb.v; END; END` | `<<outerb>> DECLARE v integer:=3; BEGIN DECLARE v integer:=7; BEGIN RETURN wrongb.v; END; END` | 42P01 |
| conflict | 列变量冲突 | `#variable_conflict error DECLARE i integer:=7; BEGIN RETURN (SELECT t.i FROM q.t t); END` | `#variable_conflict error DECLARE i integer:=7; BEGIN RETURN (SELECT i FROM q.t t); END` | 42702 |
| assign | 赋值表达式 | `DECLARE v bigint; BEGIN v:=q.pick(1::integer); RETURN v; END` | `DECLARE v bigint; BEGIN v:=q.no_call(1::integer); RETURN v; END` | 42883 |
| io | PL转换I/O退路 | `DECLARE v integer; BEGIN v:='1'::text; RETURN v; END` | `DECLARE v integer; BEGIN v:=q.no_call(); RETURN v; END` | 22P02（原值见证） |
| if | IF全分支 | `BEGIN IF p THEN RETURN q.pick(1); END IF; RETURN 0; END` | `BEGIN IF p THEN RETURN q.no_call(1); END IF; RETURN 0; END` | 42883 |
| elsif | ELSIF | `BEGIN IF false THEN RETURN 0; ELSIF true THEN RETURN q.pick(1); END IF; RETURN 2; END` | `BEGIN IF false THEN RETURN 0; ELSIF true THEN RETURN q.no_call(1); END IF; RETURN 2; END` | 42883 |
| case | CASE | `BEGIN CASE 1 WHEN 1 THEN RETURN q.pick(1); ELSE RETURN 0; END CASE; END` | `BEGIN CASE 1 WHEN 1 THEN RETURN q.no_call(1); ELSE RETURN 0; END CASE; END` | 42883 |
| case_else | CASE无ELSE | `BEGIN CASE 2 WHEN 1 THEN RETURN 1; ELSE RETURN 0; END CASE; END` | `BEGIN CASE q.no_call() WHEN 1 THEN RETURN 1; ELSE RETURN 0; END CASE; END` | 20000（原值见证） |
| while | WHILE | `DECLARE v integer:=0; BEGIN WHILE v<1 LOOP v:=v+1; END LOOP; RETURN v; END` | `DECLARE v integer:=0; BEGIN WHILE q.no_call(v) LOOP v:=v+1; END LOOP; RETURN v; END` | 42883 |
| fori | 整数FOR步长 | `BEGIN FOR i IN 1..2 BY 1 LOOP NULL; END LOOP; RETURN 1; END` | `BEGIN FOR i IN 1..2 BY q.no_call() LOOP NULL; END LOOP; RETURN 1; END` | 22023（原值见证） |
| loop | LOOP及EXIT标签 | `BEGIN <<lp>> LOOP EXIT lp; END LOOP; RETURN 1; END` | `BEGIN <<lp>> LOOP EXIT wrong; END LOOP; RETURN 1; END` | 42601 |
| continue | CONTINUE标签 | `BEGIN <<lp>> FOR i IN 1..2 LOOP CONTINUE lp; END LOOP; RETURN 1; END` | `BEGIN <<lp>> FOR i IN 1..2 LOOP CONTINUE wrong; END LOOP; RETURN 1; END` | 42601 |
| foreach | FOREACH数组 | `DECLARE v integer; BEGIN FOREACH v IN ARRAY ARRAY[1,2] LOOP NULL; END LOOP; RETURN 1; END` | `DECLARE v integer; BEGIN FOREACH v IN ARRAY 1 LOOP NULL; END LOOP; RETURN 1; END` | 42804 |
| fors | 查询FOR行形态 | `DECLARE r record; BEGIN FOR r IN SELECT i FROM q.t LOOP RETURN r.i; END LOOP; RETURN 0; END` | `DECLARE r record; BEGIN FOR r IN SELECT i FROM q.t LOOP RETURN r.nope; END LOOP; RETURN 0; END` | 42703 |
| perform | PERFORM | `BEGIN PERFORM q.pick(1); RETURN 1; END` | `BEGIN PERFORM q.no_call(1); RETURN 1; END` | 42883 |
| select_strict_multi | SELECT INTO STRICT多行 | `DECLARE v integer; BEGIN SELECT i INTO STRICT v FROM q.two LIMIT 1; RETURN v; END` | `DECLARE v integer; BEGIN SELECT nope INTO STRICT v FROM q.two LIMIT 1; RETURN v; END` | P0003（原值见证） |
| select_strict_empty | SELECT INTO STRICT零行 | `DECLARE v integer; BEGIN SELECT i INTO STRICT v FROM q.t WHERE i=1; RETURN v; END` | `DECLARE v integer; BEGIN SELECT nope INTO STRICT v FROM q.t WHERE i=1; RETURN v; END` | P0002（原值见证） |
| select_target | SELECT结果目标 | `DECLARE v integer; BEGIN SELECT i INTO v FROM q.t; RETURN v; END` | `DECLARE v integer; BEGIN SELECT i FROM q.t; RETURN v; END` | 42601 |
| insert | INSERT | `BEGIN INSERT INTO q.t(i,s) VALUES(2,'x'); RETURN 1; END` | `BEGIN INSERT INTO q.t(nope,s) VALUES(2,'x'); RETURN 1; END` | 42703 |
| update | UPDATE | `BEGIN UPDATE q.t SET s='x' WHERE i=1; RETURN 1; END` | `BEGIN UPDATE q.t SET nope='x' WHERE i=1; RETURN 1; END` | 42703 |
| delete | DELETE零命中预留 | `BEGIN DELETE FROM q.t WHERE i=1; RETURN 1; END` | `BEGIN DELETE FROM q.t WHERE nope=1; RETURN 1; END` | 42703 |
| return | 标量RETURN延迟转换 | `BEGIN RETURN '1'::text; END` | `BEGIN RETURN q.no_call(); END` | 22P02（原值见证） |
| return_path | RETURN时机 | `BEGIN IF p THEN RETURN 1; ELSE RETURN 0; END IF; END` | `BEGIN IF p THEN RETURN 1; END IF; END` | 2F005 |
| return_next | RETURN NEXT | `BEGIN RETURN NEXT 1::integer; RETURN; END` | `BEGIN RETURN NEXT q.no_call(); RETURN; END` | 22P02（原值见证） |
| return_query | RETURN QUERY行ABI | `BEGIN RETURN QUERY SELECT 1::integer; END` | `BEGIN RETURN QUERY SELECT 1::bigint; END` | 42804 |
| record | RECORD字段 | `DECLARE r record; BEGIN SELECT 1 AS i INTO r; RETURN r.i; END` | `DECLARE r record; BEGIN SELECT 1 AS i INTO r; RETURN r.nope; END` | 42703 |
| record_join | RECORD路径合流 | `DECLARE r record; BEGIN IF p THEN SELECT 1 AS i INTO r; ELSE SELECT 2 AS i INTO r; END IF; RETURN r.i; END` | `DECLARE r record; BEGIN IF p THEN SELECT 1 AS i INTO r; ELSE SELECT 2 AS j INTO r; END IF; RETURN r.i; END` | 42703 |
| rowtype | %ROWTYPE前驱 | `DECLARE r q.t%ROWTYPE; BEGIN SELECT * INTO r FROM q.t; RETURN r.i; END` | `DECLARE r q.missing%ROWTYPE; BEGIN SELECT * INTO r FROM q.t; RETURN r.i; END` | 42P01 |
| pcttype | %TYPE零命中预留 | `DECLARE v q.t.i%TYPE:=1; BEGIN RETURN v; END` | `DECLARE v q.t.nope%TYPE:=1; BEGIN RETURN v; END` | 42601 |
| raise_arity | RAISE格式个数 | `BEGIN RAISE NOTICE '%',1; RETURN 1; END` | `BEGIN RAISE NOTICE '% %',1; RETURN 1; END` | 42601 |
| raise_using | RAISE USING | `BEGIN RAISE NOTICE USING MESSAGE=q.pick(1)::text; RETURN 1; END` | `BEGIN RAISE NOTICE USING MESSAGE=q.no_call(1)::text; RETURN 1; END` | 42883 |
| exception | 异常保留局部变量 | `DECLARE v integer:=1; BEGIN BEGIN v:=2; RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RETURN v; END; END` | `DECLARE v integer:=1; BEGIN BEGIN v:=2; RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RETURN nope; END; END` | 42703 |
| exception_record | 异常保留RECORD形态 | `DECLARE r record; BEGIN BEGIN SELECT 1 AS i INTO r; RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RETURN r.i; END; END` | `DECLARE r record; BEGIN BEGIN SELECT 1 AS j INTO r; RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN RETURN r.i; END; END` | 42703 |
| found | FOUND状态 | `BEGIN PERFORM 1; IF FOUND THEN RETURN 1; END IF; RETURN 0; END` | `BEGIN PERFORM 1; IF no_found THEN RETURN 1; END IF; RETURN 0; END` | 42703 |
| getdiag | GET DIAGNOSTICS零命中预留 | `DECLARE n bigint; BEGIN UPDATE q.t SET s='x'; GET DIAGNOSTICS n=ROW_COUNT; RETURN n; END` | `DECLARE n bigint; BEGIN UPDATE q.t SET s='x'; GET DIAGNOSTICS n=NO_COUNT; RETURN n; END` | 42601 |
| stackdiag | GET STACKED DIAGNOSTICS上下文 | `DECLARE s text; BEGIN BEGIN RAISE division_by_zero; EXCEPTION WHEN division_by_zero THEN GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE; RETURN 1; END; END` | `DECLARE s text; BEGIN GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE; RETURN 1; END` | 0Z002 |
| cursor | 游标零命中预留 | `DECLARE c CURSOR FOR SELECT i FROM q.t; v integer; BEGIN OPEN c; FETCH c INTO v; CLOSE c; RETURN v; END` | `DECLARE c CURSOR FOR SELECT nope FROM q.t; v integer; BEGIN OPEN c; FETCH c INTO v; CLOSE c; RETURN v; END` | 42703 |
| array_target | 数组目标 | `DECLARE a integer[]:=ARRAY[1]; BEGIN a[1]:=2; RETURN a[1]; END` | `DECLARE a integer[]:=ARRAY[1]; BEGIN a[1]:=q.no_call(); RETURN a[1]; END` | 22P02（原值见证） |
| overload | 调用点重载 | `BEGIN RETURN q.pick(1::integer); END` | `BEGIN RETURN q.pick(true); END` | 42883 |
| trigger | 触发器NEW字段 | `BEGIN PERFORM NEW.i; RETURN NEW; END` | `BEGIN PERFORM NEW.nope; RETURN NEW; END` | 42703 |
| dynamic | 动态SQL零命中拒绝域 | `BEGIN RETURN 1; END` | `BEGIN EXECUTE 'SELECT i FROM q.missing'; RETURN 1; END` | 42P01 |

| 环境id | 检查 | 正例前提 | 一处变异 | 必须拒绝依据 |
|---|---|---|---|---|
| E01 | search_path与同名遮蔽 | 固定schema候选和对应绑定OID | 插入一个图外同名候选schema到path首位 | 绑定前沿不符 |
| E02 | 冲突策略 | 冻结error/use_variable/use_column及指令 | 只改一次编译冲突策略 | PL符号映射环境不符 |
| E03 | temp劫持 | 无意外temp关系/类型绑定 | 创建一个优先解析的同名temp表 | 关系OID/前驱不符 |
| E04 | 图内真源 | 调用绑定目标有已验证图内receipt | 把一个目标receipt替换为图外同签名对象 | 缺图内授权 |
| E05 | 前驱顺序 | 关系/类型已创建并验真 | 将该前驱移到本函数之后 | 未来节点不是前驱 |
| E06 | OID身份 | 冻结callee/type/列地址 | 同名DROP/recreate一次 | 实际OID/目录前沿漂移 |
| E07 | 全状态覆盖 | RECORD两分支均有描述和字段证据 | 移除一个分支的描述凭证 | 少一个输入状态即拒绝 |
| E08 | 触发器上下文 | 131挂接全部覆盖并闭合义务 | 遗漏一个表事件上下文 | 全上下文证明不完整 |
| E09 | 日志完整 | 每片段原分析/重写树及尾标完整 | 截断一棵树的最后字节 | 证据缺失，不能降级CREATE成功 |
| E10 | 源/ABI/GUC身份 | hash与ABI/proconfig匹配 | 改一个正文或GUC字节 | 身份漂移 |
| E11 | 目录与回滚 | 允许差量精确匹配、失败根回滚 | 多一行目录差量或少一项回滚结果 | 差量/回滚不完整 |
| E12 | 分析无执行 | 原生分析不执行业务/未授权代码 | 将PREPARE换成EXECUTE一次 | 跨出证据获取允许域 |

所有后续真实测试还必须读取具体callee/operator/cast/I/O OID、参数及每层转换类型、TupleDesc字段/顺序/typmod/collation、原/重写树与前驱receipt，而不是只assert SQLSTATE或成功标志。作用域三种策略、不可达分支、NULL、零轮循环、异常前缀、record未赋形/多形态、全部trigger上下文是规则族，47对是可执行起点而非穷尽证明。额外的类型族矩阵须覆盖unknown/域/数组/复合、多态具体化、默认/命名/VARIADIC、运算符、隐式转换、typmod/collation，以及NEXT与QUERY不同ABI；每个已声明支持域都要有源码规则对应和审查，抽样百分比不能代替完整性。

## 5. 封闭世界假设与失效条件

这些是验后结论成立的环境前提，必须进入receipt或封闭环境契约；只有配置文件写了这些词不构成证据。

1. 固定实际PG16.14镜像/后端身份、目录基线、扩展与类型/运算符/转换/I/O函数。pglast16.1前端差异须有语法域对拍，不能用主版本相同替代补丁差异检查。
2. 函数原文/签名/返回ABI/owner/ACL/proconfig与调用环境均冻结；search_path、row_security、TimeZone、DateStyle、标准字符串设置及其它影响类型/解析的GUC完整记录。PL编译冲突策略及源码指令单独冻结，不能只看proconfig。
3. search_path按原文准确应用，不能统一改为pg_catalog,pg_temp。路径中schema的CREATE权限与角色成员关系受控；系统名、默认参数/重载、关系/类型名无未经核准的遮蔽。
4. 临时schema不能劫持关系/类型。省略pg_temp可能隐式优先；显式末位也需核真实解析结果。temp不参与非限定函数/运算符查找，不能机械套用一种规则。helper自身也不能改变候选集合。
5. 每个应用引用的真实OID/列地址均映射到图内稳定源身份及已完成前驱receipt；图中“将来创建”或目录已有同名对象不满足条件。类型/关系/函数/域/规则/RLS间接依赖都在闭包内，SCC只有已声明组机制例外。
6. 表列TupleDesc、dropped列、typmod/collation、复合类型、数组/域、view/rule/RLS与权限前沿均冻结。不得在分析片段之间并发DDL、DROP/recreate或更改角色；锁与目录指纹共同检测漂移。
7. owner和真实执行角色及权限受控；SECURITY DEFINER的effective role与RLS重写不能用superuser取证结果冒充。不得依赖未声明的bypassrls或额外列权限。
8. RECORD每个入口/分支/循环/异常状态均是有限且可解释的；未赋形状态、来源函数返回record、多态与调用方提供描述需有封闭的具体化义务。未知不等于NULL，更不能指定一个方便的描述。
9. 触发器全部131上下文纳入；后续挂接必须精确读回并闭合义务，外部新增挂接不在当前证明范围。事件/表/级别改变使先前上下文失效。
10. 所有绑定包含callee/operator/cast/I/O函数和重写依赖，系统pinned对象与字符串正文不持久保存的边分清；预期正文边与实际pg_depend不能强行相等。目录差量只能来自预先声明的CREATE及明确helper，不自动接纳额外边。
11. 证据桥的每个SQL片段、参数映射、状态与返回语境等价且传输完整；不执行项目正文/业务writer，不用优化后计划漏掉分支。可信目录之外的分析期代码/外部副作用无授权即拒绝。
12. 字符串PL函数运行期可能重新准备和重绑定。安装时证明只对冻结环境成立；要跨未来DDL继续成立，必须由宿主治理阻止/检测变更并重验，不能把本次无持久正文依赖误报为永久绑定。

### 永远应拒绝与暂未支持的区别

在**当前无扩展、静态封闭世界契约**下，任意运行时拼接对象名/SQL、无有限描述的RECORD或多态调用、图外/未来对象背书、未授权temp劫持/同名遮蔽、未知节点、证据缺失/漂移、分析需要执行不受控业务或外部副作用的形态，不能接受；普通CREATE成功或有限抽样不能解除这些拒绝。

“永远”指保持上述不可证明特征而不增加真源和证明时永远拒绝，不是宣布某语法关键字永远非法。有限常量动态集合、静态DELETE/游标/诊断语句可在另行完整实现与验收后扩展；本任务对这些0命中类仍默认拒绝。46个离线失败不属于永久拒绝清单；当前561项中**已证明因源形态必然永久拒绝的具体函数为0**，也没有一个因此自动通过。

## 6. 批次修订与独立模块边界

保留原B1/B4/B5来源标签用于追踪，实施分区如下。六批互斥覆盖561，不是预计一定能解锁561；43个非trigger离线失败在S4/S5吸收，不能再按“离线AST成功”作为语义支持标准。

| 新批 | 数量 | 原批对应 | 执行重点与先后 |
|---|---:|---|---|
| S1 无异常标量 | 57 | B1 57 | AST/作用域、表达式与调用、IF/过程CASE、赋值/RAISE/RETURN；先从内置标量与已验前驱形态做起，不能把57全称为无依赖 |
| S2 异常标量 | 30 | B1 28 + existing 2 | 复用S1；异常前缀、局部状态、诊断与返回；existing两项只作同强度回归，不计新增解锁 |
| S3 静态SQL | 250 | B4 250 | 标量目标SQL、PERFORM、INTO、关系/列/权限/重写及静态DML；不含分区规则识别出的行/RECORD/循环/集合；有异常者仍依赖S2 |
| S4 固定行描述 | 40 | B4 24 + B5 16 | %ROWTYPE/显式复合、整行与逐列赋值/返回；16个原离线失败在真实前驱描述上处理，不能投影生产目标 |
| S5 集合与迭代数据流 | 156 | B4 129 + B5 27 | RECORD有限形态、循环不动点、RETURN NEXT/QUERY与异常组合；先做已知固定描述的整数/数组循环，再查询循环，再多描述record及异常合流 |
| S6 触发器 | 28 | B5 28（含离线失败3） | 复用S1–S5，先单表ROW和纯拒绝STATEMENT，再多表/多事件与131挂接全部闭合 |

可复算优先级：先trigger_return/trigger_context→S6；再原B1或existing按有无exception_block→S2/S1；余下含record_declaration或loop或returns_setof_or_table→S5；余下含percent_rowtype/percent_type/returns_composite_or_record_candidate→S4；余下→S3。这里沿用旧调查的形态候选作为**排工作量分区**，不是生产分派条件；实际语义门槛必须按完整节点与证据决定。`revised-batches.json`逐id保留原标签、特征和新标签。

| 公共能力/批次 | 建议独立新模块（均未创建） | 责任与依赖方向 |
|---|---|---|
| P0 AST | `utils/q60_pl_ast.py` | 原文span、节点与合成节点区分、过程解析及目录感知声明；不执行SQL，不以投影替代真实AST |
| P0 名称 | `utils/q60_pl_scope.py` | 参数/块/标签/声明身份、冲突策略、SQL值位置映射；依赖AST与严格目录接口 |
| P0 行描述 | `utils/q60_pl_tupledesc.py` | 前驱receipt→真实类型/列描述，固定行和record描述身份；不拥有CFG或SQL执行职责 |
| S1表达式 | `utils/q60_pl_expression.py` | 逐状态PL表达式、布尔语境、转换链；消费另一路已验SQL证据契约，不拷贝PG重载算法 |
| S1/S2控制 | `utils/q60_pl_cfg.py`、`utils/q60_pl_exception.py` | CFG只管控制边；exception负责handler匹配和异常状态转移，不形成全能分析器 |
| S3语句 | `utils/q60_pl_sql_statement.py`、`utils/q60_pl_status.py` | PL INTO/PERFORM/DML语境与描述映射；FOUND/ROW_COUNT独立状态转移 |
| S4/S5流 | `utils/q60_pl_dataflow.py`、`utils/q60_pl_return.py` | 有限状态合流/不动点；独立处理RETURN/NEXT/QUERY/OUT/trigger返回ABI，避免统一返回转换错误 |
| S6环境 | `utils/q60_pl_trigger_context.py` | 图内全部挂接上下文及后续目录义务；复用描述和数据流，不另造绑定器 |

所有模块的依赖向下，SQL取证/目录访问通过严格协议；不建God dataclass或extra payload，不以兼容wrapper/re-export凑模块。公共接口先明确每字段类型与所有权，再各能力独立测试；测试落相应独立 `test_q60_pl_*` 与真实PG `test_b0_q60_pl_*`，代码实施后须受影响测试、pyright与项目覆盖率要求，README按职责触发同步。本次仅规划，不创建这些文件，也不修改 `utils/q60_post_create.py`、I0的contract/pg_analysis或其测试。

不建议继续用“B4 403数量大所以先整体做B4”作为优先级；S1/P0为其必需基础。目录描述P0需前置到S3/S4之前，43项不再额外付一套B5解析补丁成本。I0只提供经过等价性验收的SQL部分；S1仍须独立证明PL转换和过程语义。任何新批接纳均由后续单一集成点读最终字节、审查后处理，本任务不授权改pin/生成义务版本/启动后继整集。

## 7. 本次取证、只读核验及局限

合成探针限定自有 `postgres:16.14-bookworm` 容器，实际版本见 `database-after.txt`，网络为none、无发布端口或宿主挂载；只在自建q schema创建合成表/函数，所有案例连接结束即回滚，未执行原函数。主探针47组正反例94次，加6个边界探针，共**100项结果断言符合预期**。初跑97/100；常量赋值、缺失参数别名及不存在%TYPE列的SQLSTATE预期分别修正为22005、42704、42601，再用第二个自有无网络一次性容器定向复跑这3项。保留 `results-initial.json` 和定向stderr，不把预期修正藏成首次全绿。

关键读回：

- PL赋值与RETURN的 `'1'::text`→integer成功；`'x'::text`的CREATE成功，执行22P02。RETURN QUERY返回bigint而声明integer时CREATE成功、执行42804；NEXT与QUERY不能合并处理。
- EXCEPTION内变量从1改2后抛错，handler返回2；已赋形RECORD同样保留。表UPDATE后抛错，handler确认旧行仍在，证明数据库回滚与过程变量状态分离。
- variable_conflict的use_variable返回7、use_column返回1、error遇歧义42702，不能靠统一SQL参数替换。
- 默认非STRICT `SELECT i,s INTO x`返回i=1；不能把所有目标列数不等一律当非法。STRICT的零行P0002、多行P0003是运行期语义见证。
- R4的int4→int8未执行INSERT，日志包含481且helper行数0；text→int4桥42804，与合法PL I/O转换不同。

主容器与定向复跑容器均 `docker rm -f`，各自匿名卷已删除；`container-after.txt`、`recheck-after.txt`均为空。`database-after.txt`证明探针q schema残留0。`final-verification.json`核对已有文件摘要、指定输入身份、矩阵与计数、容器清理及新文档；不使用git状态为其它会话写入背书，也不改其写集。

本次只新增本文档，临时脚本/AST/矩阵/SQL/stdout/stderr/摘要均放 `/tmp/q60_task19/`。没有仓库生产代码或测试修改，因此未跑全仓pytest/pyright、未改README；未暂存/提交/推送。这里的100项是合成语义探针，**不是561函数的运行验收**，也不是独立代码审查或H/M/L=0/0/0声明。尚缺46项目录感知原AST、生产无扩展桥的PL等价子域与完整传输协议、全部状态的真实逐id验后和最终触发器义务闭合；都保留为后续实施门槛。
