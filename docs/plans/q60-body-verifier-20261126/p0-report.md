# P0：PL 原文 AST、名称作用域与行描述基础模块

日期：2026-11-26。仅新增指定 P0 模块与测试，并追加 tests/README.md；没有修改分派、pin、I0、原 SQL、F0/ACL 或其它会话写集。没有暂存、提交、推送，没有启动 v7 或完整安装集。

## 状态与限制

**交付为有限能力基础模块，完整 P0 尚未闭合，新增语义放行数为0。** 当前真实限制是：pglast 的离线 PL 解析器没有目录注入接口，无法把已核 TupleDesc 传给其编译器；因此46份原文字段目标仍不能获得原生过程 AST。目录声明绑定已通过严格协议实现，但它不等于目录感知过程解析已经完成。不能把515项语法成功说成561项语义成功。

原生 JSON 仅带行号，未带完整节点 start/end；ProcedureNode.line_anchor 是诚实的原文行锚，不是完整语句区间。token 有精确 UTF-8 字节 span，完整原字节与原生载荷保留，包含 JSON 可能省略的 NULL。尚缺所有过程节点、表达式、声明的精确区间和自动词法块归属提取；显式 Scope 构造与验证不能冒称已从 datum 表恢复全部词法作用域。以上是后续能力实施前的技术缺口，本次没有用投影、假类型、替换 %ROWTYPE 或运行业务正文绕过。

## 文件与接口

| 文件 | 当前接口与职责 |
|---|---|
| `utils/q60_pl_ast.py` | `parse_procedure(bytes) -> ProcedureAST` 保留原源摘要、正文区间、PG16原生树、完整载荷和节点路径；`body_span` 只支持未转义 dollar 正文；`source_tokens` 字符偏移转换为UTF-8字节；`bind_declaration` 通过目录协议取得声明类型/行描述并核验前驱。 |
| `utils/q60_pl_scope.py` | `BlockIdentity`/`DeclarationIdentity`/`Scope` 提供显式块、标签、参数、遮蔽及别名身份；`parameter_scope` 消费已核 ABI；`effective_policy` 合并编译策略/源码指令；`map_sql_values` 仅对 raw SQL AST 的 ColumnRef 值位置返回映射，不生成/执行SQL。 |
| `utils/q60_pl_tupledesc.py` | `DeclarationCatalog` 严格协议；`CatalogType`/`TupleDescription.validate` 核精确已验前驱及目录前沿；列保留物理attnum、dropped、OID、typmod、collation、NOT NULL；`identity` 包含来源与描述摘要；`RecordDescription` 区分未赋形与已知描述的typed-null。 |
| `tests/cli/workspace_migrations/test_q60_pl_ast.py` | 原文字节、UTF-8、合成RETURN/CASE临时变量/改写WHEN表达式/INTO目标row、目录声明、561与46逐id对照、任务19正反矩阵。 |
| `tests/cli/workspace_migrations/test_q60_pl_scope.py` | 参数/局部遮蔽、函数/块标签、别名身份、三种冲突策略、源码指令、SQL名字位置与未支持域拒绝。 |
| `tests/cli/workspace_migrations/test_q60_pl_tupledesc.py` | 真实描述契约的物理槽/身份摘要、未赋形RECORD、typed-null、图外/未来/漂移拒绝纯单元。 |
| `tests/integration/investment/test_b0_q60_pl_tupledesc.py` | 自有无网络PG16.14容器的真实目录描述读回；仅合成schema/table/domain，结束删除容器和匿名卷。 |
| `tests/README.md` | 增加测试边界、运行命令与外部样本缺失时skip说明。 |
| 本报告 | 接口、复算统计、失败逐id对照与技术缺口。 |

依赖方向：scope → ast → tupledesc → 冻结 body_contract，另复用 q60_pg16_ast 的 PG16入口/严格JSON读取。目录访问/SQL作用域解析分别由 DeclarationCatalog / ColumnVisibility 的外部同根适配器负责；P0 模块不执行 SQL、没有CFG或类型状态传播。未新增第三方依赖，复用 pyproject.toml 已有测试依赖 pglast==6.17；实际parser为(16,1)，真实后端为160014，不能以主版本相同声称全部语法已对拍。

`Scope` 由调用者显式提供经过过程解析确认的块/声明；不从离线datum名字猜归属。参数位置显式记录，入口锚不是参数原声明位置。局部声明和父块必须同源、包含关系正确；类型与别名目标须有效。SQL 列可见性须按具体AST路径由外部分析器确认，未知/歧义必须拒绝。映射范围外的RECORD字段、星号、位置参数、JOIN等节点显式拒绝，未实现S1–S6的任何表达式/CFG/SQL执行或RECORD合流能力。

## 561份原文复算

- functions.json SHA256：`45d270cd3ab4c2e24bd6c413e09d30b94bfd207a0b5dc63be599a911ef8bda2e`。
- original-parse-errors.json SHA256：`4d90ad802ba7a93b035cf9b2879edf128c06994ebb01e851d114577c576924d6`。
- 原样本总数561；每份source的SHA256逐项等于样本sha256，正文span提取等于原body。
- **515份原生语法解析成功，46份抛原ParseError；失败id及错误文本与任务19完全相同，新增失败0、减少失败0。**
- 失败分类：46/46均为 `row.field is not a known variable` 的目录行字段赋值目标缺口；本次无编码错误、源区间错误或其它类别失败。按规格分区归属S4为16、S5为27、S6为3；这些是工作量分区，非本次实施的S批次。
- 未读取/使用 structural-projections.json 构造生产AST，未将任务19的asts.json（含46份结构投影）用作成功证据；原文字段全部保留。

### 与46项原失败逐项对照

| id | 原错误与本次错误（完全相同） |
|---|---|
| `a011:s0001` | `"v_head.tenant_id" is not a known variable` |
| `a134:s0005` | `"e.event_ordinal" is not a known variable` |
| `a030:s0001` | `"scope.tenant_id" is not a known variable` |
| `a073:s0005` | `"result.cash_root_sha256" is not a known variable` |
| `a078:s0002` | `"expected.comparison_state" is not a known variable` |
| `a078:s0004` | `"expected.created_at" is not a known variable` |
| `a089:s0032` | `"scope.tenant_id" is not a known variable` |
| `a091:s0001` | `"item.oc_observed_as_of_at" is not a known variable` |
| `a068:s0013` | `"expected.created_at" is not a known variable` |
| `a072:s0006` | `"boundary.algorithm_version" is not a known variable` |
| `a101:s0004` | `"result.ineligible_finalization_state" is not a known variable` |
| `a102:s0002` | `"expected.treatment_line_id" is not a known variable` |
| `a002:s0010` | `"r.cash_before_bytes" is not a known variable` |
| `a073:s0003` | `"result.last_transaction_economic_commit_ordinal" is not a known variable` |
| `a073:s0006` | `"item.cut_transaction_snapshot_xid" is not a known variable` |
| `a105:s0010` | `"expected.ledger_receipt_version" is not a known variable` |
| `a002:s0011` | `"c.last_effect_bundle_sha256" is not a known variable` |
| `a002:s0012` | `"e.cash_projection_before_root_sha256" is not a known variable` |
| `a000:s1851` | `"v_row_p.posting_sha256" is not a known variable` |
| `a134:s0007` | `"expected.knowledge_commit_ordinal" is not a known variable` |
| `a070:s0001` | `"expected.input_manifest_sha256" is not a known variable` |
| `a117:s0001` | `"expected.input_manifest_sha256" is not a known variable` |
| `a000:s1893` | `"r.economic_state" is not a known variable` |
| `a000:s1899` | `"after_ob.economic_state" is not a known variable` |
| `a020:s0002` | `"q.tenant_id" is not a known variable` |
| `a033:s0001` | `"expected.state" is not a known variable` |
| `a041:s0004` | `"candidate.event_bytes" is not a known variable` |
| `a041:s0006` | `"order_created.order_sha256" is not a known variable` |
| `a048:s0001` | `"credit_post.account_kind" is not a known variable` |
| `a049:s0006` | `"c.tenant_id" is not a known variable` |
| `a057:s0005` | `"order_creation.state" is not a known variable` |
| `a060:s0001` | `"debit_row.tenant_id" is not a known variable` |
| `a050:s0006` | `"expected.checkpoint_id" is not a known variable` |
| `a051:s0002` | `"policy.tenant_id" is not a known variable` |
| `a122:s0020` | `"allowed.is_current" is not a known variable` |
| `a036:s0001` | `"changed_cash.reserved_minor" is not a known variable` |
| `a047:s0008` | `"unhashed_reservation.reservation_creation_sha256" is not a known variable` |
| `a057:s0009` | `"expected.state" is not a known variable` |
| `a122:s0032` | `"candidate.tenant_id" is not a known variable` |
| `a127:s0010` | `"artifact.tenant_id" is not a known variable` |
| `a127:s0011` | `"expected.state" is not a known variable` |
| `a127:s0013` | `"expected.state" is not a known variable` |
| `a061:s0006` | `"debit_row.tenant_id" is not a known variable` |
| `a060:s0002` | `"bound_tx.economic_manifest_root_sha256" is not a known variable` |
| `a134:s0009` | `"e.knowledge_commit_ordinal" is not a known variable` |
| `a135:s0002` | `"ob.continuation_sha256" is not a known variable` |

## 验证实数

- 定向pytest：**38 passed，0 failed，0 skipped**，3.37秒；其中纯单元37项、独占真实PG测试1项。未跑全套。
- 定向pyright覆盖3模块+4测试：**0 errors / 0 warnings / 0 informations**，没有新增忽略或绕过。
- 语句覆盖率（pytest-cov，非分支覆盖率）：

| 模块 | 已执行/语句总数 | 覆盖率 |
|---|---:|---:|
| `utils/q60_pl_ast.py` | 131/135 | 97.04% |
| `utils/q60_pl_scope.py` | 148/152 | 97.37% |
| `utils/q60_pl_tupledesc.py` | 60/60 | 100.00% |

覆盖率只表示这些接口的已测代码路径，不代替语义完整性。外部样本回归在缺/tmp样本时会显式skip；本次样本存在且全部执行。

PG测试真实检查160014、列号1/2/3/4、删除列的OID=0、varchar(7)的typmod=11、C排序规则OID、域数组OID、NOT NULL、未验/未来/错OID前驱与列类型变更后的指纹拒绝。夹具用容器内TCP检查最终服务，避免初始化临时Unix socket服务导致启动竞争。测试容器名前缀q60-p0-，清理后docker ps -a该前缀为空；不发布端口、不挂载目录，docker rm --force --volumes收尾。测试receipt只证明本次合成表，未冒充原图前驱。

真实PG探针不提供完整PL过程AST、SQL原/重写树、源节点逐一覆盖或生产根目录回滚验收；也未证明I0对PL表达式等价、S1–S6或正式安装通过。

## 技术阻塞与移交

尚缺：目录感知原文过程解析（46项）、所有节点精确span和自动块/声明归属。pglast公开PL接口只有parse_plpgsql_json(source)，没有可注入目录/TupleDesc的参数；仅增加目录协议不能修复该解析器内核。若继续无扩展路线，须补真正的源过程解析/定位实现并对拍PG16.14，再消费本次目录协议；本次没有伪造一个仅透传原生树的“目录感知parser”。这三项明确保留为P0未完成边界，不能把本报告当成P0完整验收或允许S批次放行的凭证。
