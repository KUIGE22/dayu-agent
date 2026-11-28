# 任务32：SQL 返回 ABI 与 SETOF/TABLE 的逐类证据

2026-11-26。新增返回证据复核模块、纯单测与真实 PG 测试，冻结模块只读。
**目标42项新增完整静态通过0/42；正式新增放行0。** 不是42项语义已经闭合。
I2的49项中原5项属于既有支持域；本次不把它们计作新增，也未重跑五份原函数。
其余2项输入类型缺口不在本任务42项范围。没有启动v7、完整安装、stage/commit/push。

## 实现与信任边界

`utils/q60_body_returns.py::verify_return_abi(request, analysis)` 返回冻结公共契约
`ReturnConversionEvidence`。它消费同一次活跃冻结分析器调用的结果，独立复核：

- 原请求摘要/位置有效；上游正文已经通过且返回证据与正文证据完全相同。
- parse/rewrite/assignment 精确顺序、2/2/4棵树、backend/xid/function/source/原CREATE摘要关联。
- 原Query与rewrite相等；两棵赋值树的源子查询表达式与原表达式相等。
- 单目标非junk、列序、源VAR的列/层级/类型/typmod/collation；481的输入输出、format=2、location=-1；
  ArrayCoerceExpr及CaseTestExpr元素身份；转换清单和两阶段结果一致。
- 未实现类别返回proved=False和“本次未实现”原因；输入摘要损坏抛ValueError。

这是有实质逐字段检查的返回证据消费者，不是透传wrapper，也不产生新的来源能力。
它**不接受JSON回执作为权威**：调用者必须直接交入活跃分析结果；纯dataclass自身不可防伪。
本模块不能重新认证已结束事务、不能代替运行内来源登记、目录/权限/正文覆盖或安装分派。
它没有连接参数，不创建对象，也没有把上游拒绝的正文升级成accepted。
冻结完整分析器只支持已证闭域，因此本任务没有通过后置复核扩大其接纳范围。

## 源码逐项对应

采用上游固定tag `REL_16_14`，已下载原文到 `workspace/tmp/q60-task32/`，源码摘要见
`source-manifest.json`。不将辅助assignment树冒称原函数返回检查后的树。

| 路径 | 固定源码位置/参数 | 本次对应结论 |
|---|---|---|
| 标量/域/枚举/范围/多范围 | [functions.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/executor/functions.c#L1734) 1734–1767：单个非junk目标，coerce_fn_result_column(rettype,-1) | 与集合基数分开；内置全集同型正例不能证明所有异型转换 |
| 两种目标投影位置 | 同文件2016–2074：原目标可修改且无sortgroupref则原地转换，否则上层VAR投影 | 本次仅消费既有无排序单目标闭域；未扩大到一般排序/集合操作返回 |
| 返回转换入口 | 同文件2040–2067：coerce_to_target_type，COERCION_ASSIGNMENT / COERCE_IMPLICIT_CAST / location=-1，随后assign_expr_collations | 复核481/数组元素节点各字段；只看到原parse/rewrite而无assignment不能通过 |
| 表列赋值入口 | [parse_target.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/parse_target.c#L579) 579起：相同context/format/location，但使用attrtype/attrtypmod，且pstate不同 | 不能仅由三个相同参数推出全部ABI等价；必须证明源与描述相等 |
| unknown | [analyze.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/analyze.c#L709) INSERT子查询抑制unknown→text；普通SELECT在1446附近解析unknown输出 | 原函数SELECT '1'已是text；直接INSERT却可获得bigint常量，二者不等价 |
| 通用转换/域/数组 | [parse_coerce.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/parse_coerce.c) coerce_to_target_type、coerce_type、coerce_to_domain及ArrayCoerceExpr分支 | 保留类型输入回调、域检查、元素转换与发生时机，不能只检查最终OID |
| 复合/RECORD | functions.c 1768–1934：先尝试单复合列，否则TupleDesc逐列、跳过dropped列；逐列使用attrtypmod | 不是单列INSERT桥；未知rettupdesc时原函数也可能延迟检查，不能把成功当形状证明 |
| 多态 | [pg_proc.c](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/catalog/pg_proc.c#L838) 838–969：伪类型例外；haspolyarg时只raw parse，不执行完整返回检查 | 缺正文树必须拒绝，即使CREATE成功 |
| SETOF/RETURN NEXT | functions.c的返回检查接口不接收proretset；执行缓存/运行协议另用returnsSet；[pl_exec.c](https://github.com/postgres/postgres/blob/REL_16_14/src/pl/plpgsql/src/pl_exec.c#L3314) exec_stmt_return_next | SQL SETOF的逐行类型检查不能代替集合基数；PL RETURN NEXT另有控制流、OUT与运行时转换 |

## 逐类等价性结论与真实正反例

“已证”仅指列明的闭域。原生CREATE成功、合成运行成功、规则源码清楚三者均不自动形成原42份正文证明。
本次所有未证扩展类别准确标注为**本次未实现**；没有证据断言整个无扩展路线数学上不可证。

| 类别 | 真实PG16.14正例 / 对抗反例 | 已证/未证及实现结论 |
|---|---|---|
| 内置标量全集 | 目录全量枚举299个具体类型（70个非数组base、6 range、6 multirange、217内置数组，数组含系统复合元素）；每型SELECT $1同型成功，SELECT $1,$1均42P13 | bool/int2/int4/int8同型、int4→int8及既有显式JSONB闭域已证；其它类型仅原生规则探针，完整转换支持本次未实现，拒绝 |
| 伪类型全集 | 26个伪类型：record/void可CREATE，11个多态参数例外仅utility日志；其它返回包括unknown被拒42P13 | record/void/多态不能当普通标量；完整实现未证，拒绝 |
| unknown时机 | 显式'1'::bigint与text返回成功；SELECT '1'返回bigint为42P13，同字面量直接INSERT准备成功；显式'x'::bigint为22P02 | 显式JSONB已消去unknown且源Datum相等的既有闭域已证；一般unknown本次未实现，拒绝 |
| 域 | 正bigint域返回1成功；返回-1的CREATE成功但调用23514，NOT NULL域调用23502；bool→域CREATE为42P13 | 本次未实现域身份/约束转换链与时机证明，拒绝。运行时约束错误本身是预期语义，并不是桥必不等价的证明 |
| typmod长度/精度 | RETURNS varchar(3)、char(3)返回6字符；numeric(3,1)返回12345.67；同声明表列分别22001/22003 | 普通函数声明不强制该返回typmod；复合属性仍会用attrtypmod。新类别完整映射本次未实现；不能通过删typmod绕过。既有仅-1已证 |
| collation | text正文显式C与POSIX均成功且树含950/951；不可collate的int为42804；函数调用结果collation可来自调用环境 | 只比较返回OID不够；既有collation=0闭域已证，其它传播/目录认证本次未实现，拒绝 |
| 数组 | int4[]→int8[]返回{1,2}；bool[]→bigint[]为42P13；正数域数组负元素运行23514 | 四种整数/布尔数组同型与元素481转换已证；一般/域/复合数组转换本次未实现，拒绝 |
| 复合/行/删除列 | 含dropped列的行类型SELECT 1,true和单ROW返回均成功；错顺序/多列42P13；单复合列表桥直接SELECT两列为42601 | 单复合列、逐列包装、物理/逻辑列序不是同一规则；本次未实现完整TupleDesc证明，拒绝 |
| SETOF/多列TABLE | SQL SETOF两行成功，标量同正文仅第一行；TABLE(bigint,bool)成功，反序/缺列42P13；同型OUT列按位置而非别名绑定 | 本次未实现集合执行协议、OUT逐列/删除列及转换证据，拒绝；不能将返回类型检查当基数证明 |
| 多态 | anyelement原样返回调用成功；缺失callee仍CREATE成功且仅2条utility消息，调用42883 | 本次未实现具体化及调用点证明，必须拒绝 |
| 集合与RETURN NEXT | 合成PL追加两行成功；标量使用RETURN NEXT为42804；SQL正文RETURN NEXT为42601；PL错误文本延迟到调用22P02 | 本次未实现PL集合控制流/数据流，拒绝；不复用SQL返回coercion作为PL证明 |
| void/DML | void无RETURNING的INSERT可CREATE且不执行；int返回同DML为42P13 | 不进入单列标量桥；完整DML来源/返回协议本次未实现，拒绝 |

上述合成函数的少量执行只用来验证返回值、约束时机及基数；没有执行原42份正文或其业务前驱。
内置全集是当前镜像具体目录的穷举；没有宣称枚举无限表达式、全部转换对或扩展自定义类型。

## 42项逐ID结算

从I2表精确选取34个返回类型项与8个TABLE项，排除5个既有JSONB通过和2个输入类型项。
重新调用只读原源选择器取得49份原字节，42/42摘要与I0-2和I2表一致。
`static-42.json`、`source-recount.json`记录复算；每项完整语义仍拒绝，**通过集合为空**。

| ID | 返回声明 | 返回证据类别 / 未实现原因 | 独立正文门禁 | 结算 |
|---|---|---|---|---|
| a073:s0004 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | 关系/重写/RLS或多语句 | 拒绝 |
| a075:s0015 | `pg_catalog.void` | 本次未实现：void/DML返回协议 | Q60_I0_2: 未证 SQL 语句 InsertStmt | 拒绝 |
| a085:s0001 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a090:s0003 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a101:s0002 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | Q60_I0_2: 未证明源节点 A_Expr | 拒绝 |
| a105:s0003 | `pg_catalog.json` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a118:s0002 | `dayu_platform.shadow_projection_receipts` | 本次未实现：复合行身份与TupleDesc | 关系/重写/RLS或多语句 | 拒绝 |
| a101:s0001 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a102:s0001 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a073:s0001 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a027:s0002 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a068:s0011 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a071:s0001 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a072:s0005 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a078:s0003 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a105:s0005 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a106:s0001 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a112:s0011 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a140:s0003 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a105:s0004 | `pg_catalog.uuid` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a132:s0025 | `dayu_platform.ledger_integrity_incident_verifier_receipts` | 本次未实现：复合行身份与TupleDesc | 关系/重写/RLS或多语句 | 拒绝 |
| a105:s0007 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a034:s0001 | `pg_catalog.bytea` | 本次未实现：该内置返回类型及调用转换链 | 关系/重写/RLS或多语句 | 拒绝 |
| a035:s0001 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a041:s0005 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a044:s0003 | `pg_catalog.json` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a047:s0001 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a047:s0002 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a047:s0003 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a047:s0004 | `pg_catalog.json` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a052:s0004 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a059:s0001 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a057:s0006 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | Q60_I0_2: 多列返回描述不在标量闭域 | 拒绝 |
| a059:s0002 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | Q60_I0_2: 未证明源节点 A_Expr | 拒绝 |
| a053:s0001 | `pg_catalog.bytea` | 本次未实现：该内置返回类型及调用转换链 | 关系/重写/RLS或多语句 | 拒绝 |
| a057:s0003 | `pg_catalog.jsonb` | 本次未实现：该内置返回类型及调用转换链 | 关系/重写/RLS或多语句 | 拒绝 |
| a059:s0004 | `pg_catalog.bpchar` | 本次未实现：字符类型/collation及声明typmod映射 | FuncCall | 拒绝 |
| a061:s0004 | `pg_catalog.json` | 本次未实现：该内置返回类型及调用转换链 | 关系/重写/RLS或多语句 | 拒绝 |
| a061:s0005 | `pg_catalog.text` | 本次未实现：字符类型/collation及声明typmod映射 | Q60_I0_2: 未证明源节点 A_Expr | 拒绝 |
| a050:s0003 | `pg_catalog.record` | 本次未实现：SETOF/TABLE逐列与集合协议 | 关系/重写/RLS或多语句 | 拒绝 |
| a123:s0011 | `pg_catalog.bytea` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |
| a127:s0009 | `pg_catalog.uuid` | 本次未实现：该内置返回类型及调用转换链 | FuncCall | 拒绝 |

按声明类型互斥计数：bpchar15、jsonb6、json4、bytea3、uuid2、text1、void1、应用复合2、TABLE8，合计42。
不能因一类原生正例成功就将该类所有原文计通过；例如JSONB的其它六项仍有调用、运算或关系缺口。

## 验证、清理与风险

最终 **58 passed in 13.57s**（23个纯单元、35个实库用例；内置类型矩阵在用例内穷举）。
新模块实际覆盖 **113/113语句，100.00%**；不是分支或无限输入覆盖率。
新增三份Python文件定向pyright：**0 errors / 0 warnings**。
全仓pyright：**305 errors / 0 warnings**，与I2留档逐字节相同，未新增/扩散；没有修改其它会话文件修这些既有错误。
有既存pytest-asyncio配置弃用提示，测试无skip。
日志为 `workspace/tmp/q60-task32/{final-tests.txt,coverage.json,pyright-targeted.txt,pyright.txt}`。

命令（均先激活项目虚拟环境）：

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task32/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_returns.py tests/integration/investment/test_b0_q60_body_returns.py -q --override-ini addopts='' --cov=utils.q60_body_returns --cov-report=term-missing --cov-report=json:workspace/tmp/q60-task32/coverage.json
pyright utils/q60_body_returns.py tests/cli/workspace_migrations/test_q60_body_returns.py tests/integration/investment/test_b0_q60_body_returns.py
pyright
```

每轮验证均自建随机名`q60-task32-*`的postgres:16.14-bookworm容器，--network none，
没有宿主挂载、端口发布或项目库连接；本机独占中继只通过docker exec访问容器loopback。
最终finally执行docker rm -fv并核容器不存在，匿名卷随-fv删除。每例整根回滚，schema与PREPARE无残留。
首次夹具误把初始化阶段Unix socket就绪当成最终TCP就绪，已改为显式-h 127.0.0.1；
一次变异测试未兼容原生树字段间换行，已改为按字段空白匹配，不改原断言目标。

十份保护文件（contract、两份pg_analysis、calls、relational、registry、post_create及v4/v5/v6 pins）
最终SHA256与任务开始逐项相同，见 `final-verification.json`。
本任务仓库写集仅新增返回模块、两份测试、本报告，并追加 `tests/README.md` 的测试说明。
临时脚本、源码副本与取证留在 `workspace/tmp/q60-task32/`；未修改任何q60_pl_*文件或其它会话写集。

仍未覆盖：42份原文的完整正文及真实来源前驱执行、其它标量转换/域/typmod/collation/复合/集合
的完整实现、多态具体化、PL RETURN NEXT数据流、恶意构造结果的来源认证、任意断连/取消及供应链hook。
这些是明确剩余实现，不宣称已完成42项闭合，不把源码规则或合成执行当正式安装验收。
没有独立review，故不声称H/M/L=0/0/0。
