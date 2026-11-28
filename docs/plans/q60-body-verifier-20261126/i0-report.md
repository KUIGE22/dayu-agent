# I0 无扩展 SQL 函数体证据桥报告

2026-11-26，任务18。**已交付冻结契约与辅助取证桥；完整 I0 语义验收尚未闭合。新增放行0，49个 SQL 目前均不能凭本桥放行。**

## 交付与冻结接口

新增文件：`utils/q60_body_contract.py`、`utils/q60_body_pg_analysis.py`、`tests/cli/workspace_migrations/test_q60_body_contract.py`、`tests/integration/investment/test_b0_q60_body_pg_analysis.py`、本报告。仅向 `tests/README.md` 增补本桥测试说明，保留其先前编辑。契约落盘即创建 `/tmp/q60_contract_ready`，此后未修改契约。

公共契约均为 frozen dataclass，无 object/Any/无类型签名/extra payload：

- `SourceSpan(start,end)`：UTF-8 原字节半开区间，`extract(source)` 严格检查边界。
- `TypeIdentity(oid,sql_name,typmod=-1,collation_oid=0)`。
- `FunctionABI(schema,name,parameter_names,parameter_types,result,returns_set=False,table_columns=(),polymorphic=False)`。
- `ObjectPredecessor(class_oid,object_oid,sub_id,identity,receipt_sha256,installed)`。
- `AnalysisEnvironment(backend_pid,transaction_id,owner_oid,search_path,row_security,security_definer,config,visible_schema_oids,predecessor_sha256)`。
- `BodyInput(source,source_sha256,body_span,abi,environment,predecessors,expected_nodes)`；`validate()` 检查摘要、字节位置、ABI 参数对齐、节点位置与前驱清单完整性，不把清单存在当作目录验真。
- `NodeCoverage(kind,span,evidence_paths,rejection_reason)`。
- `TreeEvidence(stage,backend_pid,transaction_id,statement_sha256,function_oid,source_sha256,trees)`。stage 为 parse/rewrite/shadow/assignment；shadow 保存影子自身 OID，原树/赋值辅助证据关联原函数 OID，禁止混淆。
- `ReturnConversionEvidence(category,proved,reason,conversion_oids,evidence)`。
- `BodyAnalysisResult(accepted,sqlstate,rejection,reason,coverage,evidence,returns)`；`RejectionCode` 沿用 `Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED` / `Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED`，拒绝 SQLSTATE 为0A000。

未完成的逐节点映射保留空 evidence_paths 和明确拒绝原因，不能解释为完整覆盖。接口冻结不等于证明所有字段已经有语义实现。

## 桥接口与执行边界

`capture_statement(PGConnection,statement)` 在 PG16.14 原根专用连接同步收取 NoticeResponse；这是可信 CREATE/PREPARE 分析命令的低层取证接口，不是任意不可信 SQL 的执行沙箱。
`checked_trees(capture,pid,xid,statement,parse_count,rewrite_count)` 核后端/顶层事务/语句摘要、精确消息顺序和树数。
`analyze_sql_body(connection,BodyInput)` 在源与环境准入后执行原字节 CREATE、R1 标准体影子与 R4 typed PREPARE INSERT，取得独立四阶段证据；**accepted 仍恒false**。

当前只允许无参数、无关系、单目标、受限内置类型标量 SELECT 进入组合取证。调用、图外/未来对象、CTE/JOIN/LATERAL、未证明参数作用域、用户转换类型、复杂配置与未知形态在 DDL 前拒绝。未实现完整语义不以 CREATE 成功补缺。
原函数与影子处于同 schema、owner、安全属性、search_path、row_security、可见 schema、同一顶层事务和同一冻结前沿；原 prosrc、返回 OID、安全属性与 proconfig 再读回核对。辅助表创建后出现 temp schema，仅在本无关系/无调用子域不影响正文绑定，不能外推到关系函数。

辅助 DDL 始终在 SAVEPOINT 内回滚；PREPARE 不随 savepoint 回滚，finally 查询 pg_prepared_statements 并显式 DEALLOCATE。正常和错误路径保留原根事务；上层收到失败仍须按现有协议整根回滚。本桥不释放原迁移锁，不调用业务函数，不 EXECUTE，不 EXPLAIN，不执行正文。调用方仍负责已有原锁、可信前驱图与连接独占，未接入安装入口。

## 逐类等价性结果

| 类别 | PG16.14 直接证据 | 等价性结论 |
| --- | --- | --- |
| 标量 | 无参数单目标 int4 常量；原/重写/R1 表达式逐字段相同；R4 内层源表达式相同，外层 typed VAR 经481转换至int8；R4原/重写目标相同；invoker/definer均取证 | **仅 int4 常量→int8 窄域的返回转换已证**；其它标量和完整函数仍未验收 |
| 域 | bigint域的 R4 同时含 CoerceToDomain 与481；表仍0行 | **通用等价未证，拒绝**；域依赖、约束和全部转换形态未闭合 |
| 复合 | 原函数 SELECT 两列成功；单复合列 naive INSERT 报42601；显式 ROW::复合 可取 RowExpr；未显式转换的 ROW 可能42846 | **未证，拒绝**；不能添加显式cast后声称等价，逐列/整行/丢弃列待补 |
| SETOF/TABLE | 原单列SETOF、双列TABLE均取得原/重写树；桥不降为标量 | **未证，拒绝**；集合、OUT描述及返回目标列表未闭合 |
| 多态 | anyelement正文引用不存在函数仍CREATE成功，仅外层一对树；强求正文第二对即拒绝 | **不支持，拒绝**；不得凭CREATE成功绕过具体化 |
| typmod | varchar(3)赋值桥含669；函数声明typmod不能直接当表列typmod，标量返回检查使用-1 | **未证，拒绝**；强套长度可能引入额外截断 |
| 数组 | int4[]→int8[] R4含ArrayCoerceExpr，原函数同根CREATE成功 | **通用等价未证，拒绝**；元素、域数组及多维边界待补 |
| unknown | 返回text的未知字符串在原生树中变成consttype25；错误返回保留原码 | **通用等价未证，拒绝**；处理时机不可由单个字面量外推 |

窄域同源依据：固定PG16.14 `functions.c:coerce_fn_result_column` 与 [parse_target.c:transformAssignedExpr](https://github.com/postgres/postgres/blob/REL_16_14/src/backend/parser/parse_target.c#L539) 都调用 coerce_to_target_type，采用 COERCION_ASSIGNMENT/COERCE_IMPLICIT_CAST/location=-1。该子域的返回及目标typmod均-1、非collatable、无名称空间依赖，配合四阶段表达式对拍形成窄结论。原树仍没有481，R4明确保存辅助身份；有限样例没有被外推到无限语言域。

## 取证协议、恢复与技术缺口

- 精确依赖 server_version_num=160014、libpq 同步 NoticeResponse、psycopg notice handler；不依赖 logging_collector、log_line_prefix、日志文件访问或新扩展。要求 prepare_threshold=None，避免自动准备改变树数和资源边界。
- 保存 debug_print_parse/debug_print_rewritten/client_min_messages 入口值；SET LOCAL开启on/on/log；handler仅包围一条同步命令；成功恢复精确入口值，失败由内层savepoint恢复。入口已on的情况也有真实测试。
- 语句前后读回 backend_pid/pg_current_xact_id，分别记录语句与源SHA及函数OID。本矩阵原CREATE、R1、PREPARE各有两对parse/rewrite消息，按序精确检查；多态缺正文一对即不满足完整取证。
- 丢失/多余/乱序、错会话/事务/语句、非00000诊断、截断、不平衡、尾随垃圾、NUL、超深/超限、未知节点均拒绝。回调不抛异常，超限记录overflow后在同步返回时拒绝，避免驱动吞回调异常。
- **通用 Query/utility 当前只做有界结构和封闭节点标签检查，未实现逐字段语义解析。** 窄域目标表达式另用已有严格字段解析器。完整源节点路径、可信OID/前驱/权限与目录差量尚未闭合，因而accepted始终false。上游不得将capture或returns.proved当安装许可。
- 技术阻塞是语义覆盖和等价性闭合，已经能够取得481；带参数作用域、一般重写/RLS、复杂返回描述与目录权威仍需补齐。没有据此断言必须引入C扩展；本任务未新增/安装扩展。

## 验证

仅运行两份自有测试。每次自建随机名postgres:16.14-bookworm容器，loopback随机端口，无宿主挂载；测试结束删除容器及匿名卷。每例单根BEGIN/ROLLBACK，主要11目录规范逐行摘要在辅助取证前后完全相同；准备语句零残留。开发用自有容器也单独清理。

最终 pytest：**78 passed in 1.60s**。目标四文件 pyright：**0 errors / 0 warnings / 0 informations**。
覆盖率：`q60_body_contract.py` **109/109，100%**；`q60_body_pg_analysis.py` **271/284，95%**；合计 **380/393，97%**（百分比为工具四舍五入值）。
自有开发容器及测试容器/匿名卷均已删除，最终 `docker ps -a --filter name=q60-task18` 为空。未运行其它测试或完整安装集。

```sh
source .venv/bin/activate
COVERAGE_FILE=workspace/tmp/q60-task18.coverage python -m pytest tests/cli/workspace_migrations/test_q60_body_contract.py tests/integration/investment/test_b0_q60_body_pg_analysis.py -q --override-ini addopts='' --cov=utils.q60_body_contract --cov=utils.q60_body_pg_analysis --cov-report=term-missing
pyright utils/q60_body_contract.py utils/q60_body_pg_analysis.py tests/cli/workspace_migrations/test_q60_body_contract.py tests/integration/investment/test_b0_q60_body_pg_analysis.py
```

实库矩阵覆盖转换正例、原生错误传播、作用域差异、多态漏分析、未知类型/图外未来对象/不可达缺依赖拒绝、源/ABI/OID/配置/环境漂移、超限、GUC恢复和主要目录精确回滚。信封丢树/错会话/错事务/错语句/截断/未知节点在纯单元覆盖。
尚未覆盖：完整字段语义、源节点映射、非空前驱图的实库认证、一般RLS/重写、任意扩展/hook、并发复用（接口禁止）、真实网络断连与取消的专属故障注入。未声称这些能力已经完成。

## 49个SQL逐项当前静态结论

从当前v6 not_run_after_stop_units及原body/install order调用 `_unit_source` 只读重放以下49项，原文字节/SHA与任务17逐项相同；再调用现有 `assert_closed_scalar_body` 复核。没有执行这49份CREATE或其前驱。“否”表示当前不能放行，不表示原生CREATE必败。
本桥accepted恒false，不改现有分派、pins、任何runtime-obligations版本、v1-v6封存产物或任何函数当前验后结果；未启动v7，未暂存/提交/推送。

| ID | 函数签名 | 原文SHA256 | 当前能否放行 |
| --- | --- | --- | --- |
| a073:s0004 | `dayu_platform._outcome_projection_json_v1(pg_catalog.jsonb)` | `0d9a29466315756ae8097017afb3ecd1deef663c6324ab38261c6311b3eec7fa` | 否：完整正文语义/覆盖未证 |
| a075:s0015 | `dayu_platform._touch_outcome_final_source_fence_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | `1a6c4dc921e423cba58dc9c13a1070833725a4baab8d790cacf0b0cc0a64401e` | 否：完整正文语义/覆盖未证 |
| a083:s0003 | `dayu_platform._bounded_brief_registry_manifest_v1()` | `189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb` | 否：完整正文语义/覆盖未证 |
| a085:s0001 | `dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,pg_catalog.text)` | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` | 否：完整正文语义/覆盖未证 |
| a086:s0003 | `dayu_platform._eligible_brief_pause_registry_manifest_v2()` | `b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71` | 否：完整正文语义/覆盖未证 |
| a090:s0003 | `dayu_platform._brief_settlement_event_manifest_v1(dayu_platform.settlement_knowledge_commits)` | `914712911b3e1cb2dde41c60e5550161113956e8d20019fc7f4e733acb16adcc` | 否：完整正文语义/覆盖未证 |
| a097:s0003 | `dayu_platform._threshold_brief_pause_registry_manifest_v3()` | `dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130` | 否：完整正文语义/覆盖未证 |
| a101:s0002 | `dayu_platform._ineligible_proposal_scope_v1(dayu_platform.trade_proposals)` | `60d89ff874b3c777b1fdf53c2bcc24c06a19592214282063862828086c868185` | 否：完整正文语义/覆盖未证 |
| a105:s0003 | `dayu_platform._staged_t1_ledger_integrity_key_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)` | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` | 否：完整正文语义/覆盖未证 |
| a110:s0001 | `dayu_platform._p09_precedence_registry_manifest_v9()` | `7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e` | 否：完整正文语义/覆盖未证 |
| a113:s0003 | `dayu_platform._p09_brief_pause_registry_manifest_v4()` | `2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52` | 否：完整正文语义/覆盖未证 |
| a118:s0002 | `dayu_platform._held_portfolio_interior_authority_v1(dayu_platform.shadow_projection_receipts[],pg_catalog.timestamptz)` | `9b95079bbdd2c34f5d1a0b51c950a72bd88c03786a935a1c6dc5ec126fa55549` | 否：完整正文语义/覆盖未证 |
| a101:s0001 | `dayu_platform._ineligible_proposal_digest_v1(pg_catalog.text,pg_catalog.jsonb)` | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` | 否：完整正文语义/覆盖未证 |
| a102:s0001 | `dayu_platform._ineligible_treatment_hash_v1(dayu_platform.treatment_lines)` | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` | 否：完整正文语义/覆盖未证 |
| a073:s0001 | `dayu_platform._outcome_cut_hash_v1(pg_catalog.text,pg_catalog.jsonb)` | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` | 否：完整正文语义/覆盖未证 |
| a027:s0002 | `dayu_platform._outcome_label_hash_v1(dayu_platform.assessment_correctness_labels)` | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` | 否：完整正文语义/覆盖未证 |
| a068:s0011 | `dayu_platform._common_forward_snapshot_hash_v1(dayu_platform.common_forward_return_snapshots)` | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` | 否：完整正文语义/覆盖未证 |
| a071:s0001 | `dayu_platform._outcome_confidence_bucket_stats_v1(dayu_platform.assessment_correctness_labels[],pg_catalog.int4,pg_catalog.int4,pg_catalog.text)` | `bba246a24728c2f432647f7546c0da8c38ceb147832838c6f63637760f53a4cc` | 否：完整正文语义/覆盖未证 |
| a072:s0005 | `dayu_platform._outcome_coverage_metric_hash_v1(dayu_platform.assessment_calibration_metrics)` | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` | 否：完整正文语义/覆盖未证 |
| a078:s0003 | `dayu_platform._outcome_pair_hash_v1(dayu_platform.pair_deltas)` | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` | 否：完整正文语义/覆盖未证 |
| a105:s0005 | `dayu_platform._staged_t1_ledger_integrity_hash_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)` | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` | 否：完整正文语义/覆盖未证 |
| a106:s0001 | `dayu_platform._ledger_t1_posting_set_sha_v1(dayu_platform.shadow_ledger_transactions,pg_catalog.json)` | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` | 否：完整正文语义/覆盖未证 |
| a112:s0011 | `dayu_platform._brief_p09_history_capacity_profile_hash_v1(dayu_platform.staged_p09_history_capacity_profiles_v1)` | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` | 否：完整正文语义/覆盖未证 |
| a140:s0003 | `dayu_platform._unit_ineligible_outcome_hash_v1(dayu_platform.unit_outcomes)` | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` | 否：完整正文语义/覆盖未证 |
| a105:s0004 | `dayu_platform._staged_t1_ledger_integrity_id_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)` | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` | 否：完整正文语义/覆盖未证 |
| a105:s0006 | `dayu_platform._valid_staged_t1_ledger_integrity_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)` | `69f08251dd86e85accdbd0cfdc6444bb60f0edeed4b3577372784fca1453ffd9` | 否：完整正文语义/覆盖未证 |
| a132:s0025 | `dayu_platform._read_staged_ledger_incident_authority_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | `27130df973f2714fc2d7aa644bfbe4b1d6ba980c37191cd4a158c0298926ba62` | 否：完整正文语义/覆盖未证 |
| a105:s0007 | `dayu_platform._inspect_staged_t1_integrity_publication_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)` | `772186575b35b2085f3a537fe56c19a9af2d1226fb90e8df92cc318b8dfa4086` | 否：完整正文语义/覆盖未证 |
| a034:s0001 | `dayu_shadow_execution._build_buy_admission_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_admission_reservation_memberships,pg_catalog.json,pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],pg_catalog.json)` | `65f06350c787865914d1c95d8d61ea8051fb9d7b2e95e721d54105597a98a4fb` | 否：完整正文语义/覆盖未证 |
| a035:s0001 | `dayu_shadow_execution._reviewed_buy_producer_manifest_v1()` | `78bb88d017dbe91c1d16832a3a8cd684b13311d2a4dfb85a7c2f2b937763a0c9` | 否：完整正文语义/覆盖未证 |
| a041:s0005 | `dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders)` | `69c1c6e56be1ffc96e449cb8db0c88e9b395b0761967842faa1ef520560fc8ba` | 否：完整正文语义/覆盖未证 |
| a044:s0003 | `dayu_shadow_execution._admission_pre_e_entry_v5(pg_catalog.text,pg_catalog.text,pg_catalog.text)` | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` | 否：完整正文语义/覆盖未证 |
| a047:s0001 | `dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts)` | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` | 否：完整正文语义/覆盖未证 |
| a047:s0002 | `dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts)` | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` | 否：完整正文语义/覆盖未证 |
| a047:s0003 | `dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships)` | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` | 否：完整正文语义/覆盖未证 |
| a047:s0004 | `dayu_shadow_execution._buy_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships)` | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` | 否：完整正文语义/覆盖未证 |
| a052:s0004 | `dayu_shadow_execution._reviewed_buy_combined_manifest_v1()` | `24c5009b0628365c232d668f479e8c4f1853429dc8121951c3ccb1ba5a372ae6` | 否：完整正文语义/覆盖未证 |
| a059:s0001 | `dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles)` | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` | 否：完整正文语义/覆盖未证 |
| a057:s0006 | `dayu_shadow_execution._plan_buy_fill_transition_children_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills)` | `67099249b3bd1ea1ddb4ceef5ee2406c718cf0403795810428e4866b4fc150bb` | 否：完整正文语义/覆盖未证 |
| a059:s0002 | `dayu_shadow_execution._buy_fill_effect_scope_v1(pg_catalog.jsonb)` | `baf6bbf8f8173d3c6847f6e28e5eafe93d935dfcf5b650f2a12de723dfdbb415` | 否：完整正文语义/覆盖未证 |
| a053:s0001 | `dayu_shadow_execution._build_buy_fill_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots,pg_catalog.uuid,dayu_platform.shadow_admission_reservation_memberships,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.json,pg_catalog.json,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],pg_catalog.json)` | `d00ddefb0c5708a3241b099a78c3c54e8989adaba154fa7cd77d6130ac0b2df6` | 否：完整正文语义/覆盖未证 |
| a057:s0003 | `dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles)` | `4e5b2634811fb83b3d5df4d15ff13d92a648c1f542a3bf09f4aa46e39c7a017a` | 否：完整正文语义/覆盖未证 |
| a059:s0004 | `dayu_shadow_execution._buy_fill_state_root_v1(pg_catalog.text,pg_catalog.jsonb,pg_catalog.json)` | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` | 否：完整正文语义/覆盖未证 |
| a061:s0004 | `dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations)` | `cdaf61685077f4f1f9a21d040ee7d779a872e043252edd0458a3df3b6f28a7b4` | 否：完整正文语义/覆盖未证 |
| a061:s0005 | `dayu_shadow_execution._buy_fill_t1_job_time_v1(pg_catalog.timestamptz)` | `e41ee8f16e8d7a9e6d8e70868207e6b34ae7b22c0f5477143e60c05ed02c191b` | 否：完整正文语义/覆盖未证 |
| a050:s0003 | `dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(pg_catalog.uuid,pg_catalog.uuid)` | `9c18618e1a30265d0f9ab383b14dee70f5e0c3909f3693d05587b6335daac2a3` | 否：完整正文语义/覆盖未证 |
| a123:s0011 | `dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,pg_catalog.bpchar)` | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` | 否：完整正文语义/覆盖未证 |
| a123:s0013 | `dayu_shadow_execution._verify_shadow_fill_config_origin_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar)` | `5ba816f08e9a2df60d14423212ca90fcf6797ccf466a044024b4cc906565e802` | 否：完整正文语义/覆盖未证 |
| a127:s0009 | `dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(pg_catalog.uuid,pg_catalog.uuid)` | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` | 否：完整正文语义/覆盖未证 |

契约冻结SHA256：`d74bcdd4ecada82135fd17a2f0bc9ec55da1ac977df2480485559c4bff75a151`。
