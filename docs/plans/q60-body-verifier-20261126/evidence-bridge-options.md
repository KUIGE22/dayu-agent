# Q60 函数体分析器证据桥：路线比较

日期：2026-11-26。任务17，仅调查；证据目录 `/tmp/q60_task17/`。未实现验后器、未引入扩展、未启动 v7 或完整集；新增放行 **0**。本文件不改变 design.md 的完整语义口径，也不修改其结论。

## 结论与推荐

任务15的阻塞真实存在，但“只能新增 C 扩展”目前证据不足。**R1 单独不能解决；R2 可以研究完整重现，但简化实现明显不等价；R3 是可设计的原生桥，需要用户单独裁定；R4 新发现的有类型赋值桥，已在不执行正文的标量样例中取得缺失的 OID 481。** 后者尚未证明覆盖集合、复合返回和 PL 赋值语义，不能现在宣布 I0 完成。

| 路线 | 本次判定及直接证据 | SQL 49 | PL 561 |
| --- | --- | --- | --- |
| R1 影子标准体 | 部分可行：保留调用、正文内转换与列绑定；返回转换仍缺 481，且持久树未重写 | 可作辅助 oracle，不能独立完成验后 | 可分析已正确抽取、精确类型化的嵌入 SQL；不能代替过程解析、绑定回调、数据流和返回赋值 |
| R2 自建分析 | 完整实现原则上有研究路径；本次受限原型 240/280 一致，40 处不一致，不可用于放行 | 不推荐重造完整 PG 解析器作为首选 | 过程 AST/数据流必需；嵌入 SQL 重载器仍建议交给 PG，而非再实现一套 |
| R3 受审计扩展 | 架构上有原生 API 路线；**未实施，未验证一个桥成品**；权限探针证明普通角色 LOAD/CREATE EXTENSION 受限 | 长期首选的原生证据接口候选，必须覆盖返回检查后阶段 | 原生 SQL 分析加 PL 编译/符号回调接口候选；仍需全路径类型状态分析，hook 本身不解决全部 PL |
| R4 其它 | EXPLAIN/get_function/PREPARE 目录不足；有类型 `PREPARE INSERT` 的分析树含 481，域例也含 CoerceToDomain | 推荐先做无扩展的窄范围等价性门槛验证，组合原字符串体原/重写树、R1 辅助树及返回赋值桥 | 可辅助嵌入 SQL；不能泛化为整个 PL 的验证器 |

**SQL 推荐**：若用户坚持不引入新扩展，下一步应优先验证 R4 有类型赋值桥与原 SQL 返回检查的逐类等价性、同根环境及可靠日志收取，而不是继续把 R1 当完整替代或转而重写重载算法。未证类别继续拒绝。若要求用一个有类型接口系统解决全部绑定证据，推荐先裁定 R3 的交付边界，再独立设计、审计和验收。

**PL 推荐**：完整过程 AST、作用域、控制流与 TupleDesc 数据流不可省；嵌入 SQL 优先用 PG 原生分析。无扩展时可研究 R1/R4 作为有限语句 oracle，但本次没有证明它们对 561 项普遍等价。长期推荐“过程静态分析 + 经授权的 R3 原生桥”，不是单独一个 post_parse hook。不要因此把当前拒绝项放行。

**需要用户裁定的是是否新增/交付 R3 扩展及对应权限、部署责任；不是本调查已经获准安装它。** 无扩展的后续实现也须先有具体等价性验收设计。本次没有事实依据断言“无 C 的路线绝对不存在”，也没有依据断言“已有无 C 完整路线”。

## 1. 范围、身份与复算

以当前磁盘 v6 `not_run_after_stop_units`、原 install-order/body-order 的函数 CREATE 为范围，只读重放 `_unit_source`，610 个 ID/原文 SHA256 与 task13 prescan 再次相等：SQL 49、PL 561；其中原静态候选 2、拒绝 608。49/561 是总体语言集合，608 是待解锁数，不混用。

`functions.json`、`input-manifest.json` 保存本次重放与输入摘要；没有执行完整安装或完整函数集合。`sql-source-shapes.json` 的 raw AST 复核：SQL **48 个单 SELECT、1 个单 INSERT**，参数声明未出现多态输入伪类型；标准体的多语句、utility、多态限制是路线边界测试，不能据此声称当前49项有这些阻断。调用多态内置函数仍须具体分析。PL 的 46 个离线解析失败、触发器和 RECORD 分类沿用 design.md，本次未重新运行其完整分类器。

自有容器 `q60-task17-pg-20261126`，镜像 `postgres:16.14-bookworm`，镜像身份 `sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`；实际 `server_version_num=160014`，aarch64。`--network none`、未发布端口、未挂宿主目录；镜像自动创建的数据匿名卷也已清理。只通过该容器内部 psql 取证，没有连接其它库/容器。

最终 `matrix.sql` 是一次 psql 会话中的**单根 BEGIN/ROLLBACK**；每例用 SAVEPOINT 隔离预期失败并撤销探针对象。最终运行 **332 例：280 个 R2 穷举子矩阵 + 52 个路线/环境/PL/权限探针**。52例预期 SQLSTATE 全匹配；280例保留原生成功/失败供对拍，绝非要求它们全部成功。早期开发运行已回滚，同一自有容器最终重跑后按最终产物报告，OID 以最终目录为准。

复算命令（重新执行 PG 探针需要另起同名、相同镜像的自有隔离容器；当前该容器已删除）：

```sh
python3 /tmp/q60_task17/probe.py
python3 /tmp/q60_task17/analyze.py
# 只读重放当前工作树来源；临时脚本和输出均留在本任务 /tmp 目录。
source .venv/bin/activate
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python /tmp/q60_task17/extract.py
```

`matrix.stdout`/`matrix.stderr` 是原始完整输出；`results.json` 保留预期、实测 SQLSTATE、目录树；每例同名 `.txt`/`.stderr` 提供切片。日志按 psql SQL 文件行号归属案例，而非跨后端模糊匹配；这是隔离取证工具，不是已经验收的生产日志协议。`probe-verification.json`、`r2-comparison.json` 和 `catalog-rollback.json` 保存断言及差分。

## 2. R1：影子标准体函数

| 探针 | PG16.14 实测 | 能证明的范围 |
| --- | --- | --- |
| `r1_calls_columns_casts` | `pick(smallint参数)` 选择 `pick(integer)`；FuncExpr 含被选 funcid 及转换313；varchar→text 为 RelabelType；VAR/关系OID/列号持久化 | 调用重载、正文内隐式转换、列绑定可以读回 |
| `r1_io_cast` | integer→text 显式转换产生 CoerceViaIO | 节点保留源/目标类型；I/O函数还须据类型目录映射，不能只找 funcid |
| `r1_return_int4_int8` | RETURNS bigint，正文 int4；CREATE 成功，但持久树仅 Const type23，没有481 | **缺失返回 ABI 转换，R1不能独立补齐I0** |
| `r1_return_bad` | boolean 返回 bigint，42P13 | 校验确实检查返回ABI；成功并不等于保存了检查后树 |
| `r1_return_composite_columns` | RETURNS b.t、SELECT 两列成功；存储各目标列 | 复合返回按列处理，不能套单标量模型 |
| `r1_multi_literals` | 两棵 Query；字符串 `b.fake_table b.missing()` 留作常量，不产生假依赖 | BEGIN ATOMIC支持多条DML/SELECT；字符串内容不能当标识符扫描 |
| `r1_dml_cte` | CTE+INSERT、void返回成功并保留分析树 | 标准体不局限于单SELECT |
| `r1_utility_string/standard` | 同正文含SET：字符串体成功，标准体0A000 | utility限制使通用转换不成立，不能删除语句绕过 |
| `r1_poly_string/standard` | anyelement字符串体含不存在调用仍成功；标准体直接42P13 | 多态输入路径不同，不能通用互换 |
| `r1_path_string` | 原字符串体按函数SET选择alt.pathpick | validator应用函数proconfig |
| `r1_path_standard_header_only` | 会话path=b,alt，即使头部SET为alt,b，持久树仍绑定b.pathpick | 只复制CREATE头部并不等价 |
| `r1_path_standard_session_matched` | 创建前SET LOCAL到alt,b后绑定alt.pathpick | 匹配会话环境可修复本例；不能外推全部GUC/权限 |
| `r1_qualified_param_string/shadow` | 原 `SELECT original.x` 成功；改名影子、同正文42P01 | 即使参数名类型相同，函数名限定参数作用域仍会变化 |
| `r1_view_unrewritten` | 树引用view v，未内嵌底表t的重写Query；依赖为view列 | 持久化的是分析树，不是完整重写证据 |
| `r1_rls_nonowner` | 普通owner启用row_security，持久树仍无policy过滤式 | RLS必须另拿等价身份下的重写证据 |
| `r1_rls_definer_flag` | 标志与配置可读回，但保存树仍是未重写引用 | 复制SECURITY DEFINER属性不能证明owner/权限/RLS等价 |

根因来自固定版本源码，而非“看不到481”的猜测：[functioncmds.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/commands/functioncmds.c) 的 `interpret_AS_clause` 用 `sql_fn_parser_setup` 与 `transformStmt` 生成标准体并交给ProcedureCreate；字符串体在validator中另行raw parse/analyze。双方复用核心语义转换，但入口、解析时机、函数身份及GUC生效时机不同。

[pg_proc.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/catalog/pg_proc.c) 的validator读取保存树、做重写，再调用返回检查；它不把检查后的树重新写入prosqlbody。[functions.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/executor/functions.c) 的 `check_sql_fn_retval_ext`/`coerce_fn_result_column` 对返回目标使用assignment coercion。因此“持久Query已经包含返回转换”不成立。

标准体pg_depend能记录用户callee及列依赖；字符串体相同正文的prosqlbody为NULL，缺这些持久正文边。系统pinned对象可能不记边，CoerceViaIO要追类型I/O函数，函数返回转换仍缺失；pg_depend不能替代逐节点证据。[CREATE FUNCTION官方说明](https://www.postgresql.org/docs/16/sql-createfunction.html)也区分两种正文的解析和依赖时机。

若以后研究R1，只允许影子证据作为独立产物：根事务/原锁内固定角色、owner、原参数作用域、GUC、命名空间和同一步前驱；新增名字本身不得改变候选集合。原函数OID与影子OID必须分开关联，保存原文hash和语句位置映射。临时对象必须按允许目录差集精确回滚，不能出现在安装receipt中。遇原函数名限定参数、自递归或相互递归不能擅自改正文，需额外等价证明，否则拒绝。**这些是后续要求，本次没有证明全49项满足。**

优点：原生类型裁定、节点与部分依赖容易读回；成本中等。风险集中于环境/作用域转换、返回ABI和重写缺口；加入足够补证后才可能成为组合路线，单独使用强度不足。

## 3. R2：AST + 目录自建分析

`analyze.py` 实现了一个明确受限的候选器：优先实参类型精确匹配；否则用pg_cast的直接implicit边过滤，唯一则选，多项歧义，无项缺函数；unknown保留全部候选。它没有借用PG选中结果做预测。**这不是完整func_select_candidate移植；数字衡量此基线与PG的差异，不能冒充任意完整R2实现的准确率。**

矩阵枚举8类型两两重载组合28组：smallint、integer、bigint、numeric、double precision、text、varchar、boolean；实参为8种typed NULL及unknown字面量 `'1'`/`'abc'`，每组10例，共280。用R1持久树中用户callee funcid作为PG绑定oracle；拒绝案例按SQLSTATE比较，unknown实际输入转换也计入。目录的pg_proc、pg_cast、pg_type、pg_operator快照在catalog.json。

| 维度 | 一致/总数 | 一致率 |
| --- | ---: | ---: |
| 全部 | 240/280 | 85.71% |
| 已知类型 | 218/224 | 97.32% |
| unknown | 22/56 | 39.29% |

PG实测144成功、106个42883、26个42725、4个22P02；40条全部差异在r2-comparison.json中，无随机种子问题（穷举的是上述有限矩阵，不是所有PG类型）。典型差异：

| 重载/实参 | 基线预测 | PG结果/直接原因 |
| --- | --- | --- |
| integer / double precision，smallint | 歧义42725 | 选择double precision；不能按可转换候选个数裁定 |
| smallint / text，unknown `'1'` | 歧义42725 | 选择text；unknown字符串类别规则 |
| smallint / double precision，unknown `'1'` | 歧义42725 | 选择double precision；类别及preferred type规则 |
| smallint / double precision，unknown `'abc'` | 歧义42725 | 选择后输入转换失败22P02；未知字面量转换还可能调用类型输入函数 |

另5例 `r2_special_named/default/variadic/poly/operator` 实测PG支持命名参数重排、缺省参数、可变参数打包、多态返回具体化、混合整型运算符。标准体树可读出对应NamedArgExpr/参数/ArrayExpr/具体返回类型/OpExpr。这5例只验证PG行为，受限候选器未实现它们，**不计入240/280分母，也未声称已完成这些能力的自建对拍**。

真实R2需要候选可见性/默认值遮蔽、命名重排与VARIADIC、精确/二进制兼容/类别preferred、unknown输入、domain和数组/复合、anyelement/anycompatible族、运算符和聚合窗口分类、collation/typmod、row/record、返回与赋值coercion、查询作用域/列绑定、CTE/LATERAL、重写/rule/RLS等。pg_cast不是完整可转换关系，不能简单求隐式边的任意传递闭包。[官方重载规则](https://www.postgresql.org/docs/16/typeconv-func.html)及固定版 `source/parse_func.c`/`parse_coerce.c`是参考真源。

成本判断：**很高**，接近维护一个版本固定的PG语义子系统；仅parse_func.c约2680行、parse_coerce.c约3404行，尚不含名称空间、表达式、关系作用域与重写模块。这是审计面规模指标，不是承诺照抄这些行数即可完成。少量补preferred规则能提高本矩阵分数，但无法据此宣布完整等价。版本/扩展目录/用户类型变化都可能改变结论。

“不弱于”不能用某个统计阈值定义：已声明支持的封闭语义域内，所有接受案例必须有完整节点、绑定/转换链和前驱证据，未知形态拒绝；对拍至少对该域全部规则分支穷举边界，并比较成功/失败、SQLSTATE、callee/operator OID、每段coercion及类型/collation/列绑定/重写依赖。随机生成只补充覆盖。**即使有限矩阵100%也不能证明无限语言域等价**，还需源码级规则对应与审查。当前240/280不满足投入使用条件。

## 4. R3：受审计PG原生扩展，仅评估

| 自有PG探针 | 实测 | 含义 |
| --- | --- | --- |
| `r3_existing_extensions` | 本镜像提供plpgsql；未发现plpgsql_check/plprofiler；preload均为空 | 不能假设已经有一个能用的检查器 |
| `r3_untrusted_load` | 普通角色LOAD `$libdir/plpgsql`，42501 | 不可由Q60随意加载非plugins路径库 |
| `r3_missing_bridge` | 管理角色LOAD不存在的q60_analysis_bridge，58P01 | 镜像没有桥成品；不把构想称为可用工具 |
| `r3_extension_permission` | 普通角色CREATE EXTENSION btree_gist，42501 | 扩展安装需要部署权限；没有实际创建该扩展 |

需要新C代码、PG_MODULE_MAGIC、PGXS及精确16.14头文件/工具链，交付对应服务器架构/操作系统的共享库、control与版本SQL（若打包为扩展），固定源码提交、编译参数、PG/依赖ABI、二进制摘要和构建清单。发布方对清单/包签名并由部署方验签/比对；**PG的LOAD自身不是签名验证机制**。镜像/平台包签发策略须另定，不应把macOS二进制签名混同容器内Linux库的供应链验真。

接口需类型化地返回原分析Query、重写Query、返回检查后的目标列表和全部对象地址，并绑定输入正文hash、ABI、GUC、角色、后端、根事务、语句位置、PG版本与目录前沿。应由原生解析/重写及`check_sql_fn_retval_ext`等同源逻辑生成，禁止自行伪造转换节点。

**仅post_parse_analyze_hook不足。** `source/analyze.c` 的该hook位于analyze结束，`source/pg_proc.c`后续才做rewrite和返回检查；标准体还直接调用transformStmt。单一hook不能自动捕获全部阶段。可评估显式原生分析入口重放同一路径、再检查返回ABI并序列化，或更完整的hook组合；无论哪条都必须单独证明覆盖性。规划器hook/执行函数取树可能触发不受控代码，不作为默认解决办法。

加载/事务边界：

- **CREATE EXTENSION**：部署方在Q60之前安装并验真目录对象、owner/schema/成员/ACL/版本/包摘要。不要把安装塞进Q60根事务；第4条已明确Q60不拥有创建扩展权限。
- **LOAD**：如无需启动阶段共享内存，可由受控专用连接在同一根事务内加载已交付库，再调用已安装的受限接口。普通角色只允许规定的 `$libdir/plugins/` 范围；实际库及ACL必须由部署方安排，不能授予Q60泛化superuser。也可由受限原生SQL函数首次调用自动加载，无须Q60任意LOAD权限。[LOAD官方文档](https://www.postgresql.org/docs/16/sql-load.html)
- **shared_preload_libraries**：需要启动阶段资源才考虑，必须部署方配置并重启，不能在Q60根事务内“临时SET”完成。session/local preload也不等于事务性安装。
- C库进入后端地址空间、hook注册和外部文件不是事务可回滚对象。LOAD即使位于BEGIN内也不能承诺根ROLLBACK卸载；应使用专用后端并在结束/错误时销毁连接。目录差集和内存/连接状态分别验收。[扩展打包说明](https://www.postgresql.org/docs/16/extend-extensions.html)

审计面：内存安全、资源/内存上下文、错误长跳与取消、hook链和重入、执行身份、任意SQL/文件/网络权限、分析期用户类型输入/转换及扩展回调副作用、树序列化完整性、所有失败回滚、目录前沿漂移、跨连接关联、包替换及版本升级。原生分析也不是绝对无副作用；允许类型/节点/扩展必须先限界。

成本高但集中于原生桥、权限/交付及协议验收，避免独立复刻PG重载算法；不能因此低估PL数据流的成本。当前没有桥代码、构建、签名或部署产物，因此“原生可设计”不等于“实现已经可用”。

与[裁定第4条](../q60-owner-decisions-20261126/rulings.md)一致的建议是将新桥列为**单独的部署方前置**，继承精确验真原则；既有btree_gist/uuid-ossp前置授权没有自动授权这个新扩展。新增桥的必要性、能力、发布维护方、允许对象/角色和连接加载方式需用户单独裁定。

## 5. R4：其它接口与有类型赋值桥

| 探针 | 结果 | 判定 |
| --- | --- | --- |
| `r4_get_function` | 可读原文、参数、声明返回bigint；无返回转换节点 | 元数据，不能替代分析结论 |
| `r4_prepare` | prepared目录给statement/参数类型；EXPLAIN给计划 | 未公开完整原分析Query/返回ABI |
| `r4_explain_fold` | CASE false中的pick调用消失，输出仅0 | EXPLAIN VERBOSE即使不ANALYZE也经过优化，不能枚举全部正文节点 |
| `r4_plan_return/parameter` | 本例debug_print_plan输出未提供481；常量返回可被折叠 | 不能依赖debug计划补缺；调用函数也有执行风险，仅用自建常量探针 |
| `r4_guc` | debug_print_parse/rewritten/plan可用；没有本次发现的通用“SQL返回检查后未优化树”GUC | 仅记录实测及源码检查，不声称穷尽未来所有工具 |
| `r4_typed_assignment_bridge` | bigint目标临时表，PREPARE INSERT…SELECT int4参数，分析/重写树含隐式FuncExpr 481；表行数0 | **不执行正文便取得缺失的标量assignment conversion** |
| `r4_assignment_bad` | boolean→bigint目标PREPARE失败42804 | 错类型被拒；SQL函数本身错误为42P13，需保留上下文差别 |
| `r4_assignment_domain` | 目标正bigint域，树同时有CoerceToDomain和481；行数0 | 不只单一常量；域约束未执行，不能声称运行时值合法 |
| `r1_return_composite_columns` 对 `r4_assignment_composite_naive` | 原SQL函数两列复合返回成功；单复合列INSERT同SELECT失败42601 | 简单套一层类型目标不普遍等价 |
| `r4_assignment_composite_row` | 显式ROW打包后PREPARE成功，树有RowExpr | 改写能过不等于自动证明与原ABI完全等价 |

成功的最小形式（仅说明探针，不是获准的生产实现）：

```sql
CREATE TEMP TABLE retabi (v bigint);
SET LOCAL debug_print_parse = on;
SET LOCAL debug_print_rewritten = on;
PREPARE bridge_return(integer) AS INSERT INTO retabi(v) SELECT $1;
-- 读取同后端日志中的原/重写 INSERT Query，目标表达式含 funcid 481。
DEALLOCATE bridge_return;
-- 不 EXECUTE，不 EXPLAIN ANALYZE；探针表仍为0行。
```

这个发现修正了“日志路线绝不可能拿到481”的过强外推：**原函数validator日志仍缺481，另一条原生assignment上下文能生成它。** 两者必须明确分开关联，不能冒称这是原函数检查后原树。

组合路线需逐类证明：源表达式和作用域到目标表达式的映射、使用同一assignment coercion context/format、typmod/collation/domain、整行与逐列返回/丢弃列/OUT/TABLE、SETOF、void/DML RETURNING、隐式重写、复合包装及参数具体化。不能用显式`::目标类型`代替assignment规则。helper表/临时schema的出现不得改变原绑定；DDL/event trigger与分析期副作用也要限界。

原分析/重写日志仍需完成任务15要求的关联、截断、完整树数量和错误传播协议；桥里看到481只是语义缺口的正例，不能自动解决传输可信性。对PL RETURN还存在运行时I/O fallback和RECORD形态变化，不能照搬SQL函数返回规则。优点是没有C交付物，成本中到高；风险由新交付物转到等价性证明及日志完整性，当前仅标量/域探针达到“有希望继续验证”的程度。

其它候选仅记录：视图pg_rewrite.ev_action可保存Query，但会新增目录对象且无函数参数/返回语义；把PREPARE、view或pg_get_*组合起来也没有自动得到全流程语义。当前镜像无plpgsql_check；即使另行安装第三方原生检查器，也属于R3式部署/审计前置，且必须核实是否公开完整绑定树、全部分支和返回转换，不能凭工具名宣称满足要求。

## 6. PL/pgSQL：不能只换一个SQL证据入口

| 探针 | 实测 | 对路线的约束 |
| --- | --- | --- |
| `pl_dead_missing` | 缺函数的不可达分支CREATE成功、prosqlbody NULL、false分支成功 | validator不是完整SQL绑定器 |
| `pl_dead_missing_execute` | true分支42883 | 只调用正常分支遗漏依赖 |
| `pl_expr_r1` | 把已知smallint参数的pick表达式放进SQL标准体，得到callee及313 | 简单类型化表达式可用R1作oracle |
| `pl_variable_conflict_error` | 变量i与列i冲突，调用42702 | 通用SQL影子参数绑定不能替代PL规则 |
| `pl_conflict_variable/column` | 同类语句按use_variable返回7、use_column返回1 | GUC/编译设置改变实际绑定，必须精确模拟PL解析回调 |
| `pl_record_dynamic` | CREATE成功、prosqlbody NULL；执行取不存在字段42703 | RECORD需要控制流状态/TupleDesc，不能伪造静态形态 |
| `pl_trigger_create/execute` | NEW.nope的CREATE成功；实际触发42703 | 需按全部挂接表/事件证明NEW/OLD列，不是普通参数列表 |
| `pl_trigger_r1_naive` | SQL标准体直接使用NEW.i报42P01 | R1不自带触发器/PL命名空间 |
| `pl_return_assignment` | int4表达式返回bigint成功，prosqlbody仍NULL | 没有持久返回转换证据 |

[官方实现说明](https://www.postgresql.org/docs/16/plpgsql-implementation.html)和固定版 `source/pl_comp.c`/`pl_exec.c`说明嵌入SQL的变量替换、按需准备与执行状态相关。PL过程结构、局部变量/块标签/常量、INTO和赋值目标、异常handler、FOUND/诊断信息、循环不动点、RECORD合流、RETURN/RETURN NEXT/QUERY、触发器所有上下文必须独立建模。动态EXECUTE不可因这次研究顺带支持。

- **R1适用的是已完成语义映射的SQL片段**，不是“对561个PL正文直接套BEGIN ATOMIC”。除普通参数外还要复制准确的PL变量/列冲突、限定名和记录字段含义，无法证明则拒绝。
- **R2并非唯一理论选项**；可以只自建过程AST/数据流，将SQL交给R1/R4或未来R3。若再自建SQL重载器，审计成本与偏差风险叠加。
- **R3也不能靠运行每个分支取证**；原生PL编译/SQL解析回调可提供类型与绑定基础，但对所有可达类型状态的闭合证明仍需实现。不得为准备SPI而执行真实writer或业务正文。

若选择R2，对拍必须覆盖PL全部节点语义与SQL调用点，不仅是重载成功率；变量/列同名的三种冲突策略、内外块同名与函数限定、record多形态、异常后状态、触发器各表事件/NEW/OLD、赋值与返回I/O转换、不可达缺依赖均须有对抗样例。对支持域逐规则100%一致是最低检查，**没有一个抽样覆盖率百分比能使“仅自建+抽样”自动等同原生分析器**。可声明的只有被证明闭合的子域，不能把未知状态当成功。

## 7. 后续门槛、风险与本次收尾

后续可讨论的工作顺序（本次未启动）：

1. 无扩展优先方向：把R4与SQL函数`coerce_fn_result_column`逐类对齐，固定输入/输出证据、环境与根事务，验证完整日志协议；R1只作辅助对拍。标量证明不能外推复合/集合/PL。
2. 若无扩展路线不能在所需支持域闭合，保持阻断，交用户裁定R3新交付物；不能通过只查目录或CREATE成功降级。
3. 用户同意R3后，先由部署方交付及验真，再做原生桥正负例、取消与根回滚、身份与权限审计；PL全路径分析另行验收。桥的通过不等于B1–B5或610函数已通过。

本次根事务前后对13个目录逐行规范排序后的摘要完全相同：pg_namespace、pg_proc、pg_class、pg_attribute、pg_type、pg_depend、pg_shdepend、pg_authid、pg_auth_members、pg_policy、pg_rewrite、pg_constraint、pg_extension。`catalog-rollback.json`给出前后值；探针schema和角色计数为0。没有把shadow对象当安装对象。OID分配计数等非事务内部状态不在“目录相同”声明内。

`container-removal.txt`/空`container-after.txt`证明已执行docker rm -f并核不存在；`volume-removal.txt`清理该容器唯一匿名数据卷。未新增C代码、未编译或安装任何扩展、未触碰正式数据库。

仓库只新增本文件；已有3980个受git跟踪或未忽略文件在本次前后SHA256逐项相同，见`existing-files-check.json`及最终`final-verification.json`。未暂存/提交/推送；design.md、b5-*.md、v1–v6、runtime-obligations-v3/v4、固定SQL/F0/ACL/原writers均未改。没有仓库代码/测试改动，因此未运行pytest、pyright或覆盖率，也没有触发README接口同步。

本次结论是路线可行性证据及边界，不是独立代码审查通过，也不声明H/M/L=0/0/0；最大的未覆盖项是组合桥对实际49/561逐项的等价性、生产证据关联协议、全部PL类型状态，以及尚不存在的扩展实现/部署验收。
