# 任务23：SQL FuncCall 绑定与23项静态结算

本次新增 `utils/q60_body_calls.py` 与两份专属测试。**23项全部仍拒绝，新增正文可通过项0；沿 I0-2 基线累计5/49，拒绝44/49；正式分派新增放行仍0。** 这里的5/49沿用冻结 I0-2 的已证集合，不计另一窗口 relational 模块的工作。本次没有执行这23份原 CREATE 或安装其前驱，也不宣称它们实库通过。

## 已实现的可审查支持域

- 真实 PG16.14 validator 的原 CREATE 分析/重写裁定限定与非限定调用，合法同名重载可选唯一 OID；不复制候选选择、preferred/unknown 或隐式转换搜索算法。
- 系统闭域为 `abs(int4/int8)`、`int8pl(int8,int8)` 与 `int8(int4/int2)`，完整固定 pg_proc 行、owner/ACL/EXECUTE、pg_cast 转换边逐项验真；这是一组明确的支持基线，不声称通用 pg_catalog 支持。参数与返回仅固定 bool/int2/int4/int8，typmod=-1、collation=0；仅同型返回。正文里的隐式 int4/int2→int8 及参数显式 bigint cast 均由 PG 原树证明；其它返回赋值转换仍拒绝，不把显式 cast 冒作 assignment 桥。
- `bootstrap_predecessors()` 只给出固定版本系统基线节点，不读取当前目录生成信任；调用方必须显式纳入 `BodyInput.predecessors`，并冻结 `predecessor_digest()`。分析器逐地址/身份/基线摘要/installed 检查输入，再对当前系统目录验真。每个显式 callee 与隐式转换目标都必须在图中，缺边也拒绝，不自动补边。普通用户 receipt 没有冻结接口中的可信认证入口，继续拒绝；未把自报 installed/摘要等同认证。
- 已认证的系统前驱从适配给 I0-2 的用户环境视图消去；原请求及原图摘要仍用于取证和绑定。I0-2 对非空**用户**前驱的拒绝规则没有修改，也没有为应用对象签发权限或来源回执。
- 原 search_path 必须精确为 `pg_catalog, pg_temp`，原 CREATE/header/config/owner/GUC 不改。真实临时同名 abs 函数不参与非限定函数查找；应用对象不能因此自动获得信任。普通非 superuser 的 INVOKER/DEFINER 均有正例。
- 默认参数、VARIADIC、命名参数、多态、unknown/NULL/非整数常量、未证类型/字段/运算符、关系/RLS/重写均明确拒绝。有限语法只是分析前防副作用门禁；是否通过还必须完整消费 PG 分析证据、逐节点绑定并验目录差量。

## 取证、映射与回滚

消费冻结 `q60_body_contract` / `q60_body_pg_analysis` / `q60_body_pg_analysis_2`，未改其磁盘字节。复用 I0-2 的完整字段解析、utility 原文正向序列化比对、非 pretty 同步诊断与 backend/xid/命令 SHA 关联；不是单独见到 funcid 或 CREATE 成功即通过。原 CREATE 的 parse/rewrite 必须各两棵、顺序与状态精确，未知节点/字段、丢树、截断、错会话/事务/命令均拒绝。

全 raw 节点清单独立重建、严格同序匹配，UTF8 半开区间含中文/限定名/嵌套调用/显式转换；每个节点指向自己的分析/重写结构路径。没有原始独立位置的 desugared bigint TypeName/String 共享原类型 token 区间，String 名称节点指向具体 funcid 或 funcresulttype。每个参数、源 location、参数数、转换格式、结果类型及整数 Datum 均复核。当前整数 Datum 基线按已验证镜像的小端表示，未声称大端平台支持。

原结果类型必须与 ABI 完全相同，无需额外返回转换；`ReturnConversionEvidence.conversion_oids=()` 仅表达**返回**转换为空，正文转换函数保留于完整 FUNCEXPR 树，未混用此字段。原始完整树连同源 SHA、原函数 OID 保存在冻结 TreeEvidence。

原 CREATE 的完整 pg_proc 行、namespace 主依赖、owner 共享依赖及十六目录额外差量沿用 I0-2 严格验真。成功、默认拒绝、原生 PG 错误均回滚自有 savepoint 并复核目录，GUC 精确恢复；不执行正文，不做 EXPLAIN/EXECUTE，不创建影子函数，不产生 PREPARE 资源。角色/已有目录漂移原样报错，PG 原码不吞掉。

## 23项逐ID结算（仅静态）

来源只读重放 v6 `not_run_after_stop_units`，沿用 `_unit_source`、原 SQL tokenizer 与 `compile_function_source`。23份原 SHA 与冻结 I0-2 表逐一相等；原首门禁均为 FuncCall。下列是本支持域内具体未闭合项，不把类型名字当成已认证目录类型，也不把多个阻断因素当实库诊断。

| ID | 结果及具体原因 | 原文 SHA256 |
|---|---|---|
| a085:s0001 | 拒绝：jsonb_build_object 的 VARIADIC any、jsonb_agg 聚合未证；应用复合参数、相关子查询、额外 row_security/TimeZone。 | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` |
| a105:s0003 | 拒绝：json_build_array 的 VARIADIC any 未准入；ledger_integrity_incident_verifier_receipts 复合参数及字段未证。 | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` |
| a101:s0001 | 拒绝：encode_pg_retained_json_value_v1 用户前驱来源未认证；json_build_object 变参、串接运算符、STRICT 与 character(64) 返回未证。 | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` |
| a102:s0001 | 拒绝：encode_pg_retained_json_value_v1 用户前驱未认证；treatment_lines 复合参数、to_jsonb 多态及 JSONB 运算符未证。 | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` |
| a073:s0001 | 拒绝：_economic_hash_v1_internal / encode_pg_retained_json_value_v1 用户前驱未认证；text/jsonb→json 与 character(64)、TimeZone 未证。 | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` |
| a027:s0002 | 拒绝：_outcome_cut_hash_v1 用户前驱未认证；assessment_correctness_labels 复合字段、to_jsonb 多态与 JSONB 减法未证。 | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` |
| a068:s0011 | 拒绝：_outcome_cut_hash_v1 用户前驱未认证；common_forward_return_snapshots 复合字段、to_jsonb 多态及减法未证。 | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` |
| a072:s0005 | 拒绝：_outcome_cut_hash_v1 / _outcome_projection_json_v1 用户前驱未认证；assessment_calibration_metrics 复合字段、多态及减法未证。 | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` |
| a078:s0003 | 拒绝：_outcome_cut_hash_v1 用户前驱未认证；pair_deltas 复合字段、JSONB 减法/串接、jsonb_build_object 变参未证。 | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` |
| a105:s0005 | 拒绝：_economic_hash_v1_internal / encode_pg_retained_json_value_v1 / key / knowledge_timestamp_json_v1 用户前驱未认证；复合字段、json_build_array 变参及 JSON cast 未证。 | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` |
| a106:s0001 | 拒绝：_economic_hash_v1_internal / encode_pg_retained_json_value_v1 用户前驱未认证；shadow_ledger_transactions 复合字段、嵌套 JSON 变参与字符返回未证。 | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` |
| a112:s0011 | 拒绝：_outcome_cut_hash_v1 / knowledge_timestamp_json_v1 用户前驱未认证；capacity profile 复合字段、to_jsonb 多态/JSONB 运算符/变参未证。 | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` |
| a140:s0003 | 拒绝：_outcome_cut_hash_v1 用户前驱未认证；unit_outcomes 复合字段、to_jsonb 多态/减法及 character(64) 未证。 | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` |
| a105:s0004 | 拒绝：_economic_uuid_v1_internal / encode_pg_retained_json_value_v1 / key 用户前驱未认证；复合字段、字节串接及 uuid 返回未证。 | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` |
| a044:s0003 | 拒绝：pg_catalog.json_build_object 的 VARIADIC any 明确拒绝；text→json、STRICT、应用 schema search_path 与 row_security 未证。 | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` |
| a047:s0001 | 拒绝：经济摘要/编码/_admission_pre_e_entry_v5/knowledge_* 用户前驱未认证；shadow_cash_accounts 复合字段、json_build_array 变参与额外 GUC 未证。 | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` |
| a047:s0002 | 拒绝：经济摘要/编码/_admission_pre_e_entry_v5/knowledge_* 用户前驱未认证；shadow_admission_receipts 复合字段、JSON 变参与额外 GUC 未证。 | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` |
| a047:s0003 | 拒绝：经济摘要/编码/_admission_pre_e_entry_v5/knowledge_* 用户前驱未认证；shadow_admission_reservation_memberships 复合字段、JSON 变参与额外 GUC 未证。 | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` |
| a047:s0004 | 拒绝：pg_catalog.json_build_object 变参及 knowledge_*/fee_timestamp_json_v1 用户前驱未证；三个复合输入、CASE/NULL、JSON cast、应用 path/GUC 未证。 | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` |
| a059:s0001 | 拒绝：pg_catalog.jsonb_build_object 的 VARIADIC any 明确拒绝；execution_effect_bundles 复合参数及字段未证。 | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` |
| a059:s0004 | 拒绝：_economic_hash_v1_internal / encode_pg_retained_json_value_v1 用户前驱未认证；json_build_object 变参、json 输入与 char(64)/STRICT 未证。 | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` |
| a123:s0011 | 拒绝：encode_pg_retained_json_value_v1 用户前驱未认证；release_approvals_v1 复合字段、json_build_object 变参、字符 typmod、应用 path/GUC 未证。 | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` |
| a127:s0009 | 拒绝：_economic_uuid_v1_internal 用户前驱未认证；uuid 输入/返回、bytea 串接未证；原 path 含 dayu_platform 且未显式 pg_temp。 | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` |

## 验证与复跑

最终专属两文件 **69 passed**；目标三文件 pyright **0 errors / 0 warnings / 0 informations**。新模块语句覆盖 **272/274=99.27%**，分支 **64/66=96.97%**，综合 **98.82%**，高于80%。存在项目原有 pytest-asyncio 配置弃用提示。

真实矩阵含限定/非限定合法重载、原生42725/42883、unknown拒绝、隐式/显式转换、默认参数/VARIADIC/多态真实对象与拒绝、图外/缺转换边/伪造receipt、错误search_path、错owner/ACL、普通角色INVOKER/DEFINER、temp函数可见性，以及12种真实诊断损坏注入。23项原文只静态复算。

本轮只建立一个自有 `postgres:16.14-bookworm` 容器 `q60-task23-calls-20261126`，网络 none、无发布端口、无宿主卷；本机独占libpq中继仅通过docker exec连容器loopback。容器image ID为 `sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`，server_version_num=160014。多次开发复跑复用这一个自有容器，最终清理其容器和匿名卷。没有连接项目数据库或其它会话容器。

复跑默认自行建立带 `q60.task=23` 标签的一次性 network-none 容器并在 finally 删除。仅开发者明确提供同标签的自有容器时可设置 `Q60_TASK23_CONTAINER` 复用，由该开发者收尾删除。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task23/coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_calls.py tests/integration/investment/test_b0_q60_body_calls.py -q --override-ini addopts='' --cov=utils.q60_body_calls --cov-branch --cov-report=term-missing --cov-report=json:workspace/tmp/q60-task23/coverage.json
pyright utils/q60_body_calls.py tests/cli/workspace_migrations/test_q60_body_calls.py tests/integration/investment/test_b0_q60_body_calls.py
```

运行/覆盖率/静态23项/冻结摘要/容器清理回执留在 `workspace/tmp/q60-task23/`；同步 `tests/README.md` 的专属运行方式与边界。没有改分派、audit、pin、runtime-obligations、固定SQL/F0/ACL/writers或v1–v6，没有启动v7/完整集，没有触碰 q60_pl_*、relational 模块或另会话业务写集，没有暂存/提交/推送。

未覆盖并保持拒绝：可信用户前驱认证、一般内置函数及类型、通用unknown/多态/变参/默认值、关系/聚合/复合字段/集合/域/collation/typmod和其它返回赋值。未做独立代码审查，不声明完整I0或H/M/L清零；这里只交付局部闭域能力及23项静态拒绝账。
