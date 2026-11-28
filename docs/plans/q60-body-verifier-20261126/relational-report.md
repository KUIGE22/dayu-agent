# 任务24：关系查询闭域与14（+2）项静态结算

结论：**16项全部仍拒绝，静态新增可通过0；正式新增放行0。** 本次没有执行这16份原始 CREATE、没有安装其前驱，也不宣称它们实库通过。新模块的实库正例是独立合成的闭域查询，不能外推到原文。

## 已实现边界

新增 `utils/q60_body_relational.py`，消费冻结 BodyInput/BodyAnalysisResult、原 capture 接口与闭域目录/环境检查，未改三个冻结模块。独立解析 PG16.14 关系树，不修改冻结解析器的全局 schema，也不安装扩展。

- FROM 的派生关系、非递归 CTE（顺序可见性与嵌套同名遮蔽）、VALUES、多列内部查询、别名、子查询、内连接/CROSS JOIN、LATERAL、相关层级、EXISTS/标量 SubLink。列号/类型/typmod/collation、CTE 列向量与层级、VAR 语法绑定、FROM/JOIN 的 RTE 映射逐字段检查。普通命名参数/函数名限定参数不改写；无法对应 VAR 或与 PREPARE 不等价则拒绝。
- 返回只接受 bool/int2/int4/int8 单标量同型；输入同域。原函数校验器原分析树必须和完整重写树相等；原树与独立 PREPARE 的整棵绑定树去位置后相等，禁止执行正文、EXECUTE、EXPLAIN 或优化树替代。
- PREPARE 没有返回赋值上下文，证据阶段明确为 **SHADOW**，绝不冒充赋值转换树。本支持域按 PG16.14 scalar/base 同型规则没有额外转换；一般转换、TABLE/复合/集合返回仍拒绝。原同型返回检查与辅助源绑定分别留证。
- 每个 raw 节点保留 UTF8 源区间及 parse/rewrite/shadow 路径；目标/表达式/CTE/VALUES/FROM 有具体绑定路径。ColumnRef 的 String 拼写在转换中消去，映射到已验证 VAR。没有独立 location 的结构节点使用所属父区间，区间不冒称最小 token 跨度。
- 精确入口要求 `search_path=pg_catalog, pg_temp`、原 owner/角色/根事务/后端与冻结可见 schema、配置、PG160014；用户不能通过传入自报类型元数据、receipt 或 installed=True 绕过。
- 原 CREATE 在 savepoint 内，pg_proc 全行及依赖差量沿用冻结检查；原 CREATE/辅助命令前后以及 finally 回滚的十六目录摘要核对。准备语句显式释放，原生 PG SQLSTATE 传播；没有给自己创建任何运行期安装回执。

## 未实现而保持拒绝的关系权限边界

**物理关系的可信来源认证没有完成。** 冻结 `ObjectPredecessor` 只有地址、identity、receipt_sha256、installed；没有可独立核验的来源/owner/ACL 内容或认证接口。不能把当前目录、自报摘要或当前 superuser 权限当作认证真源。因此任何物理关系（应用表、catalog、temp、view）都在 CREATE 前拒绝；图外、错 schema/owner/ACL、伪 receipt 均不会进入分析。

这不是“已支持可信物理表”的声明：本模块没有这条正向放行路径。测试中 owner/ACL/RLS/view 反例也不能解释为已经实现了来源认证或一般权限比较器。CTE 仅在词法作用域内免物理关系认证，非递归同名 CTE 自身体仍可引用外层/物理同名对象，未用全局名称集合漏报。

外连接/NATURAL/USING、范围函数、聚合/一般调用、运算符/转换、字符串/unknown/collatable 类型、一般返回描述与额外 GUC 没有自动放宽。以上拒绝范围明确保留，未修改原源以适应支持域。

## 14项逐id静态结果

原字节由 v6 `not_run_after_stop_units`、原 body-order/install-order 和 `_unit_source` 只读重放；16个源 SHA256 逐一与 `i0-2-report.md` 表相等。单元测试也固定核对该集合与摘要。源门禁是本模块离线 AST 门禁，不是 PG 运行结果；右列补充同一原文的其它独立阻断。

| ID | 结果 / 当前离线首门禁 | 具体拒绝原因 |
|---|---|---|
| `a073:s0004` | 拒绝；`未证源节点 FuncCall` | `jsonb_object_agg/jsonb_each`、CASE、转换的调用/聚合语义未证；原 path 仅 pg_catalog，不能改源补 pg_temp。 |
| `a090:s0003` | 拒绝；`未证源节点 CoalesceExpr` | 物理表 shadow_settlement_obligation_events 无已认证图前驱；此外 TABLE、用户复合输入、Coalesce/聚合和 row_security 配置未证。 |
| `a118:s0002` | 拒绝；`未证源字段 SelectStmt` | 用户复合数组与复合返回、unnest 范围函数、整行 h.*、排序/LIMIT 未证；不是把 h 当物理表即可解决。 |
| `a071:s0001` | 拒绝；`未证源节点 FuncCall` | TABLE 多列 ABI、用户复合数组、范围函数、聚合/FILTER、计算/转换及 TimeZone 未证。 |
| `a132:s0025` | 拒绝；`未证源节点 A_Star` | 应用范围函数需调用点/前驱证明；复合返回 q.*、用户类型与 row_security 配置未证。 |
| `a105:s0007` | 拒绝；`未证源节点 A_Star` | TABLE 中含应用复合类型、q.* 与应用范围函数；调用/返回描述和 row_security 等原配置未证。 |
| `a034:s0001` | 拒绝；`未证源节点 FuncCall` | CTE 名称 scope/keys 均按词法作用域识别，未误报为物理表；用户复合输入/数组、应用调用、聚合及额外 GUC 仍未证。 |
| `a035:s0001` | 拒绝；`未证源字段 A_Const` | VALUES 关系形态可识别，但原文是字符串双列 TABLE；text/collation/unknown 到返回列的描述与赋值未证，原 path 未列 pg_temp。 |
| `a041:s0005` | 拒绝；`未证源节点 FuncCall` | VALUES/LATERAL 可识别；用户复合输入、TABLE 返回、应用调用/聚合/运算和额外 GUC 未证。 |
| `a052:s0004` | 拒绝；`未证源字段 A_Const` | VALUES 字符串双列 TABLE；text/collation/unknown 返回赋值未证，原 path 未列 pg_temp。 |
| `a053:s0001` | 拒绝；`未证源节点 FuncCall` | CTE/关系作用域可盘点；用户复合输入/数组、应用调用、聚合/运算及额外原配置未证。 |
| `a057:s0003` | 拒绝；`未证源节点 A_Expr` | CTE/LATERAL 的关系形态与作用域可识别；用户复合参数、jsonb_each 范围函数、A_Expr/聚合/调用仍未证。 |
| `a061:s0004` | 拒绝；`未证源节点 TypeCast` | VALUES 可识别；用户复合参数、TypeCast、text/JSON 及聚合/应用调用、额外原配置未证。 |
| `a050:s0003` | 拒绝；`未证源节点 TypeCast` | treatment_lines、baseline_allocation_batches、baseline_allocation_lines、quant_decision_slots 四个物理关系无已认证图前驱；另有应用调用、TABLE/用户复合类型及额外 GUC。 |

## 另外2项

| ID | 结果与同源判断 | 具体拒绝原因 |
|---|---|---|
| `a057:s0006` | 拒绝 | 不同源：正文无关系，直接返回两列应用调用；属于 TABLE 返回描述、用户复合 ABI 与调用点证明，本关系模块不解锁。 |
| `a123:s0013` | 拒绝 | 同源：EXISTS 内连接真实关系；release_approvals_v1/quant_artifacts 无来源认证，USING、行比较、应用调用及原 path/GUC 亦未证。EXISTS 的存在性语义本身已在闭域正例证明。 |

## RLS与一般重写

**在本模块支持域内仍构成不可证类别，明确拒绝；不是对所有无扩展算法的不可能性断言。** 实库分别创建 view 与启用/FORCE RLS 的表。RLS 案例切换到有 SELECT 权限的非 superuser/nonowner reader，重写诊断确实出现 `hasRowSecurity true`；view 重写确实出现底表子查询。原分析与重写不等价时拒绝，没有用 postgres 绕过 RLS 的结果证明等价，也没有忽略 policy/rule 依赖。

这些直接取证案例独立测试 `_checked` 的默认拒绝；正式分析入口仍在物理关系前置门禁拒绝，不替这两类签发通过。

## 验证实数与写集

两份本任务测试 **103 passed in 18.23s**；目标三文件 pyright **0 errors / 0 warnings / 0 informations**。覆盖率 **492/493行，99.80%**（pytest-cov 整数显示99%，1行未覆盖）。正例与对抗反例均有真实 PG16.14；包括 CTE 遮蔽、LATERAL/非法非 LATERAL、别名歧义、相关查询、图外关系/伪来源、错 schema/owner/ACL、缺列/错类型、RLS、view、错后端/根事务/摘要/缺树/状态和 VAR 描述漂移。多行标量子查询只做分析，未假设其运行时唯一性；21000 等值/基数运行结果不在安装期证明内。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task24/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_relational.py tests/integration/investment/test_b0_q60_body_relational.py -q --override-ini addopts='' --cov=utils.q60_body_relational --cov-report=term-missing --cov-report=json:workspace/tmp/q60-task24/coverage.json
pyright utils/q60_body_relational.py tests/cli/workspace_migrations/test_q60_body_relational.py tests/integration/investment/test_b0_q60_body_relational.py
```

pytest 仅有项目既存 asyncio fixture loop 配置弃用提示。测试自建 `postgres:16.14-bookworm --network none`，无端口发布/宿主挂载；独占本机中继只向 docker exec 的容器 loopback 传 libpq 字节。每轮结束删除自有容器及匿名卷，最终 q60-task24 容器计数0；未接触项目库和其它容器。仅运行上述两份测试及离线来源重放，没有运行完整集/v7。

本任务写集：新模块、两份新测试、本报告，以及 `tests/README.md` 的关系测试说明。临时探针/日志/原始诊断、16项摘要/静态结算、coverage/pyright/最终核对均在 `workspace/tmp/q60-task24/`。三个冻结模块、原计划目录所有已有文件、post_create 与已登记 pins 的前后 SHA256 相同，核对见 `final-verification.json`。其它会话文件未归入本任务写集；未暂存/提交/推送。

未改分派、audit、runtime-obligations 版本、pins、固定 SQL/F0/ACL/writers、PL 模块或 v1–v6；正式新增放行保持0。没有独立审查结论，不宣称完整 B3/I0 或 H/M/L=0/0/0。主要未完成项是可信物理关系来源/owner/ACL 正向认证、一般重写/RLS 的语义证明、调用与集合/复合返回；这16项均保留拒绝。
