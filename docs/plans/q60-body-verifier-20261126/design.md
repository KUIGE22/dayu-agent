# Q60 完整函数体语义验后器：610 函数分类与分批设计

本文件为任务 14 的只读调查与实现设计，日期 2026-11-26。没有实现新 handler，没有运行 v7 或完整安装集，没有改变验后许可。当前仍为 **608 拒绝、2 静态候选接受；610 项运行验收均未在本任务发生**。

## 1. 数据边界、精确性与可复算性

集合严格来自 `docs/plans/q60-formal-20261125/dependency-closed-run-v6.json` 的 `not_run_after_stop_units`，读取原 install-order/body-order，逐项调用现有 `_unit_source`，只纳入原始 `CREATE FUNCTION`，排除同属 function 对象类别的 ALTER 等步骤。610 个 id、原文 SHA256 与 `workspace/tmp/q60-task13/prescan.json` 全部逐项相等：SQL 49、PL/pgSQL 561。不是从 blocked/tainted 或全仓扫描拼凑集合。

取证目录 `/tmp/q60_task14/`：

- `extract.py`、`functions.json`、`input-manifest.json`：来源重放、原文、输入及 utils 字节身份。
- `classify.py`、`classification.json`：逐函数特性、调用候选名、源摘要、互斥批次、每个特性的完整 id 集及全特性两两交集矩阵；`declared_types` 提供各声明类型的完整 id 集。
- `builtin-overloads.json`：自有 PG16.14 的 pg_catalog 同名重载族计数，仅用于统计形态。
- `probe.py`、`probe-results.json`、`00_*.sql/.log` 至 `21_*.sql/.log`：22 个带断言的隔离前提案例，全部符合预期；错误案例的非零退出码是预期拒绝，并非漏跑。

复算（从本工作树执行，不运行原 task13 脚本，避免它覆盖历史产物）：

```sh
source .venv/bin/activate
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python /tmp/q60_task14/extract.py
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python /tmp/q60_task14/classify.py
```

SQL 使用 PG16 原生 raw AST；PL/pgSQL 特性使用生产 tokenizer（剔除注释、字符串替换成单 token）与离线 PL AST 交叉核查。离线 PL AST **515 成功、46 无目录记录字段而失败**，失败 id/原因完整保留。它不是 PG 目录语义分析器，失败不代表原函数实际无法 CREATE，不能改声明类型或吞异常后宣称验证成功。

下表计数是源形态集合的精确计数，不是完整绑定计数：`FuncCall` 是 SQL 真实语法节点，聚合候选还需目录 prokind；PL 调用候选采用标识符加括号形态，可能包含类型修饰与 CTE 列名/别名，不得作为调用点白名单或依赖证明。重载族命中不是成功解析，隐式转换是否实际插入也不能由 raw AST 精确得出。**在禁止重放完整集的本任务里，不能诚实地给出 610 个函数“实际隐式转换命中数”或“安装通过数”**；以下分别提供精确的需解析形态数和精确的批次目标数，不伪造实库结论。

## 2. 分类总表

0 表示全集确实未检出该形态；各行可重叠，不能求和当函数总数。代表 id 取原集合顺序前两项；空集用 `—`。
### sql（49）

| 特性 | 函数数 | 代表 id |
|---|---:|---|
| 限定调用 FuncCall | 34 | a101:s0001, a102:s0001 |
| 非限定调用 FuncCall | 19 | a073:s0004, a085:s0001 |
| 调用名落在 pg_catalog 多重载族 | 27 | a085:s0001, a090:s0003 |
| 调用/运算/共同类型需要 PG 重载或隐式转换分析 | 41 | a073:s0004, a085:s0001 |
| 显式 TypeCast | 24 | a073:s0004, a083:s0003 |
| 多段 ColumnRef（含复合参数字段） | 25 | a075:s0015, a085:s0001 |
| 聚合语法/已知聚合名候选 | 7 | a085:s0001, a090:s0003 |
| 窗口 | 0 | — |
| JOIN | 5 | a041:s0005, a053:s0001 |
| 子查询（SubLink/RangeSubselect） | 8 | a085:s0001, a034:s0001 |
| CTE | 3 | a034:s0001, a053:s0001 |
| LATERAL | 3 | a041:s0005, a057:s0003 |
| RangeVar（含需区分的 CTE 引用） | 7 | a085:s0001, a090:s0003 |
| INSERT | 1 | a075:s0015 |
| UPDATE | 0 | — |
| DELETE | 0 | — |
| MERGE | 0 | — |
| 写操作并集 | 1 | a075:s0015 |
| 多语句 | 0 | — |
| SECURITY DEFINER | 3 | a132:s0025, a105:s0007 |
| 配置 search_path | 49 | a073:s0004, a075:s0015 |
| search_path 恰为 pg_catalog,pg_temp | 31 | a075:s0015, a083:s0003 |
| search_path 含应用 schema | 14 | a034:s0001, a041:s0005 |
| search_path 未显式列 pg_temp | 5 | a073:s0004, a101:s0002 |
| RETURNS SETOF | 0 | — |
| RETURNS TABLE | 8 | a090:s0003, a071:s0001 |
| SETOF/TABLE 并集 | 8 | a090:s0003, a071:s0001 |
| 返回 TABLE/RECORD/限定应用类型候选 | 10 | a090:s0003, a118:s0002 |
### plpgsql（561）

| 特性 | 函数数 | 代表 id |
|---|---:|---|
| DECLARE | 467 | a075:s0001, a075:s0018 |
| %TYPE | 0 | — |
| %ROWTYPE | 97 | a086:s0013, a097:s0013 |
| RECORD token | 54 | a075:s0018, a149:s0001 |
| 控制流并集 | 505 | a071:s0002, a075:s0001 |
| IF | 501 | a071:s0002, a075:s0001 |
| CASE（含 SQL CASE） | 56 | a109:s0001, a136:s0001 |
| LOOP（含 FOR/WHILE/FOREACH） | 104 | a149:s0001, a149:s0004 |
| PERFORM | 259 | a075:s0018, a086:s0013 |
| RAISE | 513 | a071:s0002, a075:s0001 |
| INSERT | 21 | a078:s0004, a068:s0013 |
| UPDATE | 41 | a075:s0008, a075:s0018 |
| DELETE | 0 | — |
| 写操作并集 | 46 | a075:s0008, a075:s0018 |
| 动态 EXECUTE | 0 | — |
| EXCEPTION WHEN 块 | 124 | a101:s0008, a111:s0001 |
| RETURNS trigger/event_trigger | 28 | a075:s0001, a075:s0008 |
| NEW/OLD/TG_* 并集 | 26 | a075:s0001, a075:s0008 |
| NEW | 26 | a075:s0001, a075:s0008 |
| OLD | 14 | a075:s0001, a075:s0018 |
| TG_* | 19 | a075:s0001, a075:s0018 |
| 其它函数调用形态候选 | 543 | a071:s0002, a075:s0001 |
| 限定调用形态候选 | 534 | a075:s0018, a134:s0001 |
| 非限定调用形态候选 | 195 | a071:s0002, a075:s0001 |
| SECURITY DEFINER | 460 | a075:s0008, a075:s0018 |
| 配置 search_path | 561 | a071:s0002, a075:s0001 |
| search_path 恰为 pg_catalog,pg_temp | 68 | a071:s0002, a075:s0001 |
| search_path 含应用 schema | 491 | a134:s0001, a134:s0006 |
| search_path 未显式列 pg_temp | 427 | a124:s0012, a124:s0014 |
| RETURNS SETOF | 12 | a078:s0004, a081:s0001 |
| RETURNS TABLE | 50 | a109:s0001, a111:s0001 |
| SETOF/TABLE 并集 | 62 | a109:s0001, a111:s0001 |
| 返回 TABLE/RECORD/限定应用类型候选 | 112 | a086:s0013, a097:s0013 |
| DDL/事务/CALL token | 0 | — |
| 离线 PL AST 无法完成 | 46 | a011:s0001, a134:s0005 |

### 声明类型与交叠

DECLARE 467 个函数。词法声明清单中，常见类型命中函数数为 text 362、json 313、bigint 310、bytea 298、numeric 278、jsonb 22、integer 20、uuid 20、boolean 18、timestamptz 14；不把类型别名合并成已完成的 OID 绑定。RECORD token 54 中，53 个是显式局部声明，另一个形态须结合返回/声明 AST 区分。%ROWTYPE 97、%TYPE 0；全部限定类型名及代表 id 见 `classification.json#/declared_types`。每一函数可声明多个类型。

| 语言 | 两特性交集 | 函数数 |
|---|---|---:|
| SQL | 限定调用 ∩ 非限定调用 | 13 |
| SQL | 显式转换 ∩ pg_catalog 多重载族 | 17 |
| SQL | JOIN ∩ CTE | 2 |
| SQL | CTE ∩ LATERAL | 1 |
| SQL | 写操作 ∩ RETURNS TABLE | 0 |
| PL | DECLARE ∩ %ROWTYPE | 97 |
| PL | DECLARE ∩ RECORD token | 54 |
| PL | PERFORM ∩ RAISE | 248 |
| PL | 写操作 ∩ EXCEPTION 块 | 23 |
| PL | 离线 AST 失败 ∩ trigger 返回 | 3 |
| PL | trigger 返回 ∩ NEW/OLD/TG_* | 26 |

完整交叠不是只列上述样本：JSON 的 `overlap_matrix[language][featureA][featureB]` 对所有非空特性给出精确交集；零命中特性与任何集合交集均为 0。每个 `features[language][feature].ids` 可以独立求交复算。

## 3. “完整验证”的验收定义

“完整”是**此安装步骤、冻结目录和源语义下，每个正文位置均已解析、绑定、检查，并精确解释 CREATE 的允许目录差量**，不是证明业务算法正确或以后允许任意 DDL 仍永久维持绑定。保持已有 ABI、原文字节、owner/ACL、配置、实际 OID、主/共享依赖、其它目录零漂移、失败整根回滚检查；新增正文能力只能扩大已有同强度证据的覆盖面。

### 3.1 调用点、表达式与类型

每个调用记录源 span、参数表达式类型/OID/typmod/collation、命名参数重排、默认参数、VARIADIC/多态具体化、候选可见性、PG 实际选中的唯一 `pg_proc` OID/签名。唯一是 PG 规则裁定后的唯一，不是同名目录只许一条；真实合法重载必须接受，歧义必须保留 PG SQLSTATE 拒绝。记录 `FuncExpr`、`Aggref`、`WindowFunc`、`OpExpr`、`ScalarArrayOpExpr` 及转换节点；同时解析运算符的实现函数、共同类型、域/数组/复合类型、typmod 与 collation。不能仅验证显式 `FuncCall`，漏掉运算符和输入输出转换。

表达式的 CASE/COALESCE/NULLIF/数组/行构造/NULL/unknown 字符串和参数都必须经 PG 实际类型规则；字段必须绑定复合类型与 attnum/字段类型，记录 dropped 列、列权限及整行引用。`regclass/regtype/regprocedure` 和 `to_reg*`、对象名字符串不能因强制转换成功就当静态依赖：必须证明常量对象名的完整解析与授权，动态值仍拒绝。

### 3.2 关系、作用域与 DML

关系绑定记录 namespace、rel OID/relkind，列记录 attnum/type/typmod/collation；CTE/子查询别名、相关层级、JOIN USING/NATURAL、LATERAL 可见性、整行与 `*` 展开、聚合/窗口上下文逐项覆盖。必须识别 CTE 引用而非凭全局名称集合跳过关系检查。SELECT/INSERT/UPDATE/DELETE/MERGE 分别核目标关系、列映射、RETURNING、默认/生成表达式、规则与 RLS 重写依赖；当前 SQL 只有 INSERT 1 个，PL 有 INSERT/UPDATE，无 DELETE，不能因此提前支持未实现的 DELETE/MERGE。

需要原分析树与重写树两份证据；两者依赖的并集包含 view/rule/RLS 扩展对象，不能只看优化后计划，因为常量折叠或分支剪枝可能移除正文位置。分析/规划可能触发用户类型输入、support/planner hook 或 IMMUTABLE 求值；能力分派必须在同根内限制允许节点与可信目录，禁止为了取证执行不受控正文。

### 3.3 search_path 与 SECURITY DEFINER

`pg_catalog,pg_temp` 表示系统对象优先、当前会话 temp 关系/类型最后；不是没有 temp，也不是只能使用 pg_catalog。temp schema 不参与非限定函数/运算符查找。应用对象需限定名；限定调用仍需检查重载、候选权限和类型转换。

探针 20 实证：省略 pg_temp 时，临时同名 pg_class 会隐式排在显式 pg_catalog 前；显式 `pg_catalog,pg_temp` 后 pg_catalog 获胜；临时 abs 函数不改变非限定 abs 调用。其结果不能被简化为“配置了 search_path 就安全”。

**源事实：只有 SQL 31 + PL 68 = 99 个函数恰为该双项配置；SQL 14 + PL 491 = 505 含应用 schema；SQL 5 + PL 427 = 432 未显式列 pg_temp（两组可重叠）**。不能篡改原文统一重写为双项配置。按原 proconfig 精确验证，构建 namespace 可见性环境，拒绝意外临时绑定；SECURITY DEFINER 还需核 owner、执行与对象访问权限、row_security/GUC 对分析环境的影响。若某配置/权限组合无法在冻结约束下证明，保留拒绝，不“修正”固定源。

### 3.4 依赖、顺序和目录差量

每个引用地址统一成 `(classid,objid,objsubid)` 加稳定源身份：函数签名、关系限定名/列号、类型/域/数组与 collation 等。用户对象必须映射到冻结图节点和已验证安装 receipt，并证明该步骤前已完成；仅在目录中存在不够，未来步骤会创建也不够。pg_catalog 系统对象需匹配 PG16.14 基线；不能给图外同名对象自动背书。`%ROWTYPE`、输入/输出类型及整个复合行也构成依赖。跨函数递归组遵守原 SCC/group 机制，并在组未完成前维持未验状态，不能用未来成员偷渡普通前驱要求。

预期正文依赖来自绑定树/PL 符号表；CREATE 前后实际 `pg_depend` 与 `pg_shdepend` 做精确差量。**两种集合不得强行相等**：字符串函数正文不记录持久正文边，系统 pinned 对象也可能省略依赖行；要明确证明哪些边由 ABI/namespace/owner 持久化、哪些正文边只是安装期语义绑定证据。多出的边必须解释并精确匹配，缺失的预期持久边拒绝；不允许自动把“实际看到什么”当作期望。源图遗漏实际绑定目标，先报告图缺口，不能在 verifier 内静默补边。

## 4. PG 分析器与自建 AST 的职责

### 4.1 SQL：优先复用真正分析器，不能只复用 CREATE 成功

PG16.14 对非多态字符串 SQL 正文，在 `check_function_bodies=on` 时进行 analyze/rewrite 与返回 ABI 检查，并应用函数 proconfig；成功表示当时分析成功，歧义调用会失败。多态输入例外：可能只做 raw parse，探针 06 的不存在函数仍可 CREATE。安装后字符串正文仍可能重新解析绑定。

探针 04 以 smallint 参数调用 `pick(integer)` / `pick(text)`：`debug_print_parse` 在 CREATE 的 validator 路径产生真正分析树，可读出选中的用户 `funcid`、smallint 参数 OID 21、integer OID 23，以及 `funcformat=2` 的隐式转换函数 313。目录中 `prosqlbody IS NULL` 且到 pick 的 `pg_depend` 正文边为 0。**因此不能从 prosrc 或 pg_depend 反推出调用点绑定**。

建议的 SQL 证据管道：保留原 CREATE 一次执行，在严格限定 PG16.14 的同会话内取得 validator 的完整分析/重写树；用语句标识、backend/session、源哈希、函数 OID、配置与目录快照绑定证据，逐节点反查稳定对象和前驱 receipt，最后做原有目录差量。探针已证明内置 `debug_print_parse` 可获取分析树；它不是现有生产可直接消费的稳定 JSON API。实现前必须证明日志无截断/串流混入、树数量与源语句完全对应、错误传播和关联完整，并固定 nodeToString 版本；任一证据缺失都拒绝，不能把日志中出现一个 funcid 当成功。

可先做日志路线的技术门槛验证；若无法在现有连接与权限下可靠收取，则使用**有类型的 PG 分析桥**获取同一路径原/重写 Query（新增受审计 PG 扩展才有此能力，当前未授权安装/实施），或完整实现并与 PG 做差分的绑定器。不能直接选日志丢失就退回成功标志的弱方案。

探针 05 的 SQL 标准 `RETURN` 正文保留 prosqlbody，且记录对 pick 的依赖，探针 08 中 DROP 被阻止；它证明持久证据的差别。**禁止把固定字符串源换成该语法**，也不能用一个转换后的影子函数证明原函数已绑定：参数作用域、GUC 与表示均可能变化。可作为独立差分 oracle，须逐节点证明转换等价并回滚其目录副作用，不能作为本设计默认验后证据。

源码证据：[PG16.14 pg_proc.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/catalog/pg_proc.c) 的 ProcedureCreate/fmgr_sql_validator、[postgres.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/tcop/postgres.c) 的 pg_analyze_and_rewrite_withcb/pg_rewrite_query。文档区分字符串与 SQL 标准体的持久依赖：[CREATE FUNCTION](https://www.postgresql.org/docs/16/sql-createfunction.html)。

### 4.2 PL/pgSQL：必须补完整过程 AST 与数据流

内置 validator 检查过程语法、声明类型与部分 ABI，编译过程结构，并不对所有 SQL/表达式执行 SPI_prepare。需自行建立：作用域/参数/局部常量与变量/块标签符号表、赋值目标类型、SQL INTO 与 RETURN QUERY、全部条件/循环/异常 handler、RAISE USING 参数、FOUND 与 GET DIAGNOSTICS 的类型约束。每个嵌入 SQL/表达式都交给 PG 类型分析，而不是自己重写 PG 重载算法；PL 变量与 SQL 列冲突必须精确模拟 `plpgsql.variable_conflict`、标签限定和位置解析。

%ROWTYPE 必须查冻结关系及列描述；RECORD 需要逐控制流边传播 TupleDesc，多个可能形态要全部验，未知形态拒绝。不可只验证“走过的路径”。循环要类型状态不动点与不兼容状态拒绝，不是穷举运行。RETURN/RETURN NEXT/OUT/TABLE、行字段赋值及 NULL/域约束需按语义上下文核验。

触发器需将图内各触发器声明的表、事件、行/语句级、NEW/OLD、TG_* 环境映射到全部调用上下文，逐种类型验；表/类型在验证时必须已有可信前驱。未来 trigger 节点只能提供待核关联义务，不能当成已经安装的对象；其 CREATE 时再次核精确关联，最终义务闭合前不能宣布整体完成。未知未来挂接或运行时对象名不在已证明范围。

动态 EXECUTE：当前 0 个，禁止顺带支持任意 SQL。未来仅对可证明的有限常量集合逐个分析、参数类型与标识符引用都可封闭时再考虑；一般动态 SQL、DDL/事务继续拒绝。探针 18 展示内置 validator 不分析动态字符串。

[PG16.14 pl_handler.c](https://github.com/postgres/postgres/blob/REL_16_14/src/pl/plpgsql/src/pl_handler.c) 的 plpgsql_validator 使用测试编译；[PL/pgSQL 实现文档](https://www.postgresql.org/docs/16/plpgsql-implementation.html) 说明首次执行嵌入命令时才进行 SPI 准备。这与下面独立实测一致。

## 5. 一次性 PG16.14 取证结论

容器名 `q60-task14-pg-20261126`，镜像 `postgres:16.14-bookworm`，`--network none`，无端口、无宿主卷；只通过 docker exec 内部 psql。没有连接项目数据库或其它容器。取证后已执行 `docker rm -f`；`container-removal.txt` 保存删除回执，`container-after.txt` 为空，确认自有容器不再存在。`probe-results.json` 的 22 个案例均断言实际退出码/预期 SQLSTATE；另见 `verification.json` 的关键读回内容断言。

| 案例 | 实测结果 | 能证明/不能证明 |
|---|---|---|
| 01/02/03 | SQL 歧义 42725、缺函数 42883、缺列 42703 | 非多态 SQL CREATE 确实做调用/列语义检查 |
| 04 | 日志含选中 funcid 与隐式 smallint→int4 转换；prosqlbody NULL、正文依赖 0 | 分析器结论可从关联分析树取得，不能从 prosrc/依赖取得 |
| 05/08 | 标准体持久 Query，TRACKED=1；DROP 2BP01 | 标准体与字符串体有不同依赖语义，不能偷换固定源 |
| 06 | 多态 SQL 中缺函数仍 CREATE 成功 | “check_function_bodies=on 总能完整验”是错误前提 |
| 07 | 固定双项 search_path 下未限定应用调用 42883 | CREATE 检查应用了函数配置 |
| 09 | 字符串函数原结果 10，DROP 原 callee/新建另一重载后结果 20 | CREATE 时分析不保证运行期永不重绑定 |
| 10/11 | PL 缺函数分支 CREATE/显式 validator/false 路径成功；true 路径 42883 | validator 不绑定所有分支 |
| 12/13 | PL 缺关系 CREATE/validator 成功；调用 42P01 | 不预先分析每条 SQL 的关系/列 |
| 14/15 | PL 声明缺类型 42704、过程语法 42601 | 声明/过程结构确有检查，不能说 validator 完全不检查 |
| 16/17/21 | PL 错返回文本 CREATE 成功，执行 22P02；SQL 错返回类型 CREATE 42P13 | PL 返回表达式类型检查有延迟，SQL/PL 能力不可混同 |
| 18/19 | 动态缺关系、NEW 不存在字段，CREATE/validator 均成功 | 动态正文与触发器行描述不被完整核验 |
| 20 | temp 优先级与函数不搜索 temp 的三个读回断言成立 | path 的语义必须按对象类别区分 |

开发期曾用 smallint 对 integer/bigint 两重载尝试取成功样本，PG 实际报 42725；它说明“可隐式转到几个类型就挑更窄的”不是 PG 规则。随后成功样本改用 integer/text 并重建自有 evidence schema，最终 22 例全部重跑，不能把原先推测当作根因证据。`probe-intermediate.json` 保留开发中间结果。

## 6. 批次设计与精确目标数

每项恰好进入一个批次，互斥：85 + 11 + 38 + 403 + 71 = **608**，再加现有静态接受 2 = **610**。这些是能力实现后应逐项争取解锁的**精确源形态目标数**，不是本次已解锁数，也不是只加关键词就必然通过数。图中缺前驱、路径/权限风险、未封闭 RECORD 或未知节点仍必须拒绝；实际解锁数必须由后续同强度验后逐 id 核实。本任务实际新增放行数 **0**。

下表按目标数 / 估计 Codex 轮数中点排序，满足工作量收益比较；轮数含实现、反例、真实 PG 小矩阵、pyright 与独立审查修复，均为估计，不是工时承诺。依赖顺序另列，不能把收益排名当执行拓扑。

| 收益排序 | 批次/目标数 | 形态精确分区与新能力 | 风险/估计轮数 |
|---:|---|---|---|
| 1 | B4：403 | 非 B1 且离线 PL AST 成功、无触发器/动态/DDL；补 SELECT INTO、关系/列、ROWTYPE/RECORD 数据流、循环、集合/复合返回和静态 INSERT/UPDATE；复用 B1/B3 | RECORD 形态合流、异常后变量状态、列变量冲突、RLS；10–16 轮，约 31.0 项/轮 |
| 2 | B1：85 | PL 无关系/写/记录行类型/循环/触发器/动态/DDL且非集合/复合返回；补标量/void 过程 AST、参数/局部变量、赋值、IF/CASE、PERFORM、RAISE、EXCEPTION，及限定/非限定调用绑定 | 82 个含限定调用候选，80 个 DEFINER；不是无依赖闭合体，需自有类型/权限/前驱证据；4–7 轮，约 15.5 项/轮 |
| 3 | B3：38 | SQL 排除 B2 后全体；应用函数/复合返回、关系/列、CTE/JOIN/LATERAL、聚合、SETOF/TABLE、INSERT | 14 个关系形态、其余可因应用调用/返回形态进入；必须覆盖重写与作用域；4–7 轮，约 6.9 项/轮 |
| 4 | B5：71 | PL 剩余集合 = 离线 AST 失败 46 ∪ trigger 返回 28，交集 3；补目录感知过程解析/行字段、触发器全环境和剩余复杂行绑定 | 离线失败不等于运行失败，不能合成假类型绕过；10–18 轮，约 5.1 项/轮 |
| 5 | B2：11 | SQL 非关系、单语句、无写且标量返回；调用均非限定或 pg_catalog 限定；补 casts/operators/arrays/CASE/时间格式及复合输入字段，使用 PG 分析证据 | 不等于参数全为内置标量；字符 typmod、JSON/多态内置必须具体化；3–5 轮，约 2.8 项/轮 |

现有 2 个为 `a000:s1611`、`a000:s1616`，保持原严格判据，不计新增收益。

B1 包含现有极窄 PL 语法以外的简单形态；B2 也包含常量 JSON 转换，不能因没有 FuncCall 就漏掉 cast 验证。批次划分规则逐行保存在 `classify.py`，完整各批 id 在 classification rows，不用主观取样外推解锁数。

## 7. 模块写集、并行边界和集成版本

所有下列文件均是**后续建议写集**，本任务没有创建这些 utils/tests 文件。每批主体落独立新模块，复用的是下层稳定类型契约，禁止互相拷贝解析或通过透传 wrapper 保持兼容。

| 所有者/批次 | 独占新模块与测试文件建议 | 依赖 |
|---|---|---|
| 集成者的公共前置 | `utils/q60_body_contract.py`、`utils/q60_body_pg_analysis.py`；`tests/cli/workspace_migrations/test_q60_body_contract.py`、`tests/integration/investment/test_b0_q60_body_pg_analysis.py` | 首先固定严格类型的输入、完整 source-span 节点覆盖、解析/重写证据与 OID/前驱映射契约；日志/分析桥可行性先验收 |
| B1 | `utils/q60_body_pl_scalar.py`；对应新 test_q60_body_pl_scalar/test_b0_q60_body_pl_scalar | 公共契约与标量 PG 类型分析 |
| B2 | `utils/q60_body_sql_scalar.py`；对应新 test_q60_body_sql_scalar/test_b0_q60_body_sql_scalar | 公共契约，不依赖 B1 实现 |
| B3 | `utils/q60_body_sql_relational.py`；对应新 test_q60_body_sql_relational/test_b0_q60_body_sql_relational | B2 的表达式语义能力及公共 PG 分析契约 |
| B4 | `utils/q60_body_pl_static.py`；对应新 test_q60_body_pl_static/test_b0_q60_body_pl_static | B1 符号表/过程节点、B3 关系语义；若规模需要，拆独占 `q60_body_pl_dataflow.py`，不形成 God module |
| B5 | `utils/q60_body_pl_trigger.py`、`utils/q60_body_pl_row_binding.py`；对应独立新测试 | B4 数据流、原图 trigger/表契约，解析工作可前置调查 |
| 唯一集成者 | 仅其可改 `utils/q60_post_create.py` 的分派、版本 pin 真源/生成入口，以及相关 README | 接纳已审查模块，精确穷尽分派并保留默认拒绝 |

可以并行：公共契约定稿后，B1 与 B2 实现、B3 反例/作用域夹具、B5 触发器环境清单与46条解析失败调查；各自新模块/新测试独占，不共享编辑分派或 pin。不能并行接纳：B3 的最终绑定契约依赖 B2；B4 的通过依赖 B1/B3；B5 的最终验证依赖 B4。公共接口变更先单人裁定和冻结，不能由多个批次自行扩展 payload。宿主生命周期/强约束层不因验后设计改变，不向业务运行入口泄漏工具实现。

建议集成节奏：

1. I0：先验收公共 PG 分析证据管道；只增基础能力、默认仍拒绝，没有新的放行声明。不能稳定取证则停在设计/明确技术阻塞。
2. I1：合并独立审查通过的 B1+B2，统一重算来源/pin、生成新 `runtime-obligations-v5`，原 v1–v4 字节保留。
3. I2：B3+B4 完成后一个集成点升 `runtime-obligations-v6`；该文件名与历史 `dependency-closed-run-v6` 是不同版本空间，避免误覆盖。
4. I3：B5 验收后一个集成点升 `runtime-obligations-v7`。这只是未来报告命名建议，**不授权启动 dependency-closed v7 或运行完整集**。

每个集成点由单一集成者写分派/pin/报告，逐项保留前版历史验证和来源后继，读取最终磁盘字节后才能冻结；全体模块全部覆盖后才允许提升报告语义能力声明。不得为某批先删掉历史 pin 断言或先改当前 pin 接受未审源码。

## 8. 每批的验证与明确排除的弱方案

每个模块需要正例加对抗反例：同名重载且合法唯一/真歧义、unknown/隐式/显式转换、命名/默认/VARIADIC/多态、运算符与域；临时同名对象/额外应用 schema；正确对象但图外或尚未安装；CTE 同名遮蔽、相关/LATERAL 与别名冲突；不可达分支缺依赖；RECORD 多形态与触发器不同表列；正文/ABI/配置/OID 漂移、额外目录/依赖写、日志少一棵树/错会话/截断/未知节点都必须 fail closed。保留原已通过范围与原拒绝案例，正例也运行真实 PG16.14 小矩阵。代码/测试必须按项目要求通过受影响测试、>=80%目标覆盖率和 pyright；README 仅在职责触发时同步。当前仅新增设计文档，无生产代码变更，无必要运行全仓测试或 pyright。

已排除：

- “CREATE 成功 + check_function_bodies=on 就通过”：丢失绑定证据，漏多态、PL 延迟分析与未来重绑定。
- “pg_proc.prosrc 字节相等 / pg_depend 没异常就通过”：不能证明正文调用/类型/关系，削弱现有语义验后。
- “同名对象存在、to_regprocedure 存在、只查一个自选签名”：不是 PG 调用点重载裁定，漏转换与图前驱。
- raw AST/正则/关键词白名单未发现危险就放行；把本次词法候选直接用于生产分派：遗漏语义、作用域和未知节点。
- PREPARE/EXPLAIN 或影子函数当完整 oracle：只有参数/作用域/环境等价且取得未优化分析树才可辅助，普通 EXPLAIN 会折叠遗漏节点，还可能规划期执行代码。
- 一次执行、只走正常分支、捕获所有异常继续、用 SAVEPOINT 回滚业务调用当验证：漏其它路径，也不保证外部副作用可回滚。
- 默认 plpgsql_validator 或 extra_warnings/extra_errors 代替过程分析；跳过 RECORD/触发器未知字段。
- 把固定 AS 字符串正文改成 SQL 标准体、改 search_path、把复合声明伪造成 RECORD、改固定 SQL/F0/ACL/writer 来取易通过样本。
- 自动接纳图外同名对象、未来前驱或意外 pg_depend 边；将审计来源 pin 等同于运行验收。

本设计保持完整语义口径，不引入“仅字节固定”级别。尚未证明的正文继续拒绝；每批只有证据闭合后的具体函数才能计入实际解锁。

## 9. 最终只读边界复核

`verification.json` 的六组断言全部通过：610 个唯一 id/互斥批次、所有特性集合和两两交集、22 个 PG 预期结果、关键绑定/隐式转换/路径读回、输入与全部 utils Python 文件摘要不变、文档关键证据齐全。`status-before.txt` 与 `status-after.txt` 只差本设计新目录。没有修改已有仓库文件、暂存、提交、推送或启动正式后继运行；临时脚本与证据全部位于 `/tmp/q60_task14/`。全仓测试和 pyright 未运行，本任务没有生产代码或仓库测试变更。
