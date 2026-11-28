# Runtime obligations v6：I2 正文来源接线

v6 报告：`docs/plans/q60-formal-20261125/runtime-obligations-v6.json`，**4226414 bytes**，SHA256 **`f26da6a90f4ee13da08d00d015afcc3542fc50c3fdd2a7672c6d9a4178988bc6`**。
与 `dependency-closed-run-v6.json` 属于不同版本空间；后者原字节不动。

## 当前权威与检查

独立入口 `python -m utils.q60_runtime_obligations_v6` 先核固定来源，再复用原 v5 完整来源/义务重放并增加 I2 证据。
旧 audit 默认仍验证 v5，v1–v5 JSON/README 全部原字节保持；新版本不将新源码倒签进历史。
独立信任根为 `utils/q60_obligations_v6_pins.py`，逐份来源/报告变异均拒绝，不从现读目录自动采纳变化。
输入包含三份正文模块、v6生成器、原件基线、固定图/停止报告和新增测试；原v5所有输入仍独立复算。
767项义务、4 extension、13 replacement、25 ACL、13 generated和全部check_contracts保持不变。
runtime_verified_steps=0、runtime_validation_status=not_run、installable=false；静态支持与局部正文证据不构成安装验收。

calls/relational 通过 `q60_body_contract.TrustedPredecessors` 显式参数消费真实来源；PG桥核确切登记实现、物理连接和根。
CREATE前核全部用户函数候选或唯一限定物理表；PG分析后核实际OID、参数/列/权限/完整重写树与同型返回。
关系还保留独立 PREPARE 同源树比较；原系统函数固定基线和标量节点闭域均保持。
PG标量入口可显式复核同根能力，不新增用户调用、关系或类型语义；其公共认证函数供上面两个入口读取实际前驱。
字典、自签协议和直接构造ObjectPredecessor仍拒绝；图边、已完成步骤、有效登记、当前完整影像缺一不可。
探针回滚前撤销所有登记；清理持有预先认证的账本，不在PG INERROR状态重新认证而阻塞回滚。

ONLY的protobuf JSON省略false，utility正向模型精确补 `inh=false`，继续逐字节比较完整PG notice，不删字段。
普通继承读取、未知ABI、特殊调用、RLS、一般重写、复杂返回保持拒绝；不改post-create分派或默认拒绝。

## 授权冻结源码后继

| 来源 | 改前 bytes / SHA256 | 改后 bytes / SHA256 |
|---|---|---|
| `utils/q60_body_calls.py` | 22436 / `274dee677d53d9abde499f7e8f393608758b80bc308e6168acf7ac5573480ad9` | 27465 / `bb9e999c225c635475ee8d631e3982f19b593d00dc76e482e9d5585622c9e5d2` |
| `utils/q60_body_pg_analysis_2.py` | 64506 / `3c5a94005c7f012bf052b59f5a810c504b11b92f08f846267c6e0c995c47e707` | 66044 / `33cc1540f83a5de32df5e4c79dfd5ad53d53bd47bf5f1752cbcba69c09fc69a0` |
| `utils/q60_body_relational.py` | 38494 / `9266c3781ec9d9921c7c5f544fb37624a096981aff71b94b3adb5e0c40873d43` | 44541 / `cf1cd6a2a3799622ebf52d363a037ae647234570eb5792469cf89c2f745cc1b0` |

只增加经登记认证的合法来源及精确原始字段模型；来源认证不替代语义证明。

## 测试逐项变化

**没有修改任何既有测试文件或断言。** 新增 `tests/cli/workspace_migrations/test_q60_body_provenance_i2.py` 与
`tests/integration/investment/test_b0_q60_body_provenance_i2.py`，逐项说明如下。

| 新增测试 | 改前 → 改后 | 为什么不更宽 |
|---|---|---|
| `test_structural_protocol_does_not_authenticate_forgery` | 无 → 参数为伪造类型；桥在接触数据库之前拒绝字典或自签协议；漏拒绝抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_only_rangevar_model_matches_omitted_false` | 无 → 参数为 ONLY 标志和期望枚举；正向模型保留真实 inh，不删除任何字段；不符抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_user_name_permission_cannot_relax_call_semantics` | 无 → 参数为带用户名字的非法调用；即使允许枚举用户名，特殊调用和 unknown 仍拒绝；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_v6_rejects_every_single_byte_source_drift` | 无 → 参数为逐份固定来源；单字节变异必须拒绝，不能现读改签；漏拒绝抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_v6_preserves_every_runtime_obligation_and_settles_49` | 无 → 参数无；真实重算保留 v5 全部业务义务、运行未验与49原件结算；漂移抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_v6_report_drift_is_not_resigned` | 无 → 参数无；报告单字节变异拒绝，原始错误不能被当前重算改签；漏拒绝抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_registered_user_predecessor_through_public_body_api` | 无 → 参数为根及类别；图内已验后且地址一致来源可绑定，回滚后永久撤销；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_body_api_rejects_each_provenance_attack` | 无 → 参数为根、类别和攻击；经公共 API 拒绝所有来源伪造/漂移/回滚；漏拒绝抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_root_end_cannot_reactivate_body_capability` | 无 → 参数为根和类别；根结束后用新根环境重建请求仍不得复用旧来源；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_scalar_bridge_consumes_same_root_capability_without_new_semantics` | 无 → 参数为根；标量桥验证能力后仍仅证明原闭域，并在回滚撤销登记；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_registry_does_not_grant_unimplemented_semantics` | 无 → 参数为类别和超闭域源；登记不能放行转换、继承读取、谓词或调用关系混用；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_original_jsonb_closed_proof_is_unchanged` | 无 → 参数为根和冻结原件 ID；复跑原五份正文闭域证明；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_existing_derived_relation_contract_remains_intact` | 无 → 参数为原派生关系矩阵；通过同一容器复用原断言验证旧闭域；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_existing_system_call_contract_remains_intact` | 无 → 参数为原系统重载/转换矩阵；复用原断言保留系统基线及调用链；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |
| `test_native_pg_error_still_rolls_back_and_revokes_registry` | 无 → 参数为类别；PG 原生绑定失败仍完成保存点回滚和来源撤销，不在 INERROR 中重新认证；失败抛断言。 | 新增正反例或复用原断言；无既有测试预期降低 |

容器为自建PG16.14、network none、无端口发布/宿主挂载，finally清理容器及匿名卷；不连接项目库。
测试运行命令见 `tests/README.md` 的 I2 节。

## 静态结算

49/49原文SHA与I0-2基线一致；累计5/49，拒绝44，FuncCall解锁0/23、关系解锁0/14。
JSONB5/5；FuncCall0/23；关系0/14；A_Expr0/3；InsertStmt、BooleanTest、多列、SubLink各0/1。
44项均有独立“语义未实现”阻断（非闭域输入/返回、SETOF/TABLE等），不是仅因来源不可证而拒绝。
本轮未执行这44份原文/前驱，不能宣称其来源已经认证。五份原JSONB已复跑实库，但不升级为安装验收。
逐ID原文、源门禁、独立原因见JSON的 `i2_static_settlement.rows` 和 `../q60-body-verifier-20261126/i2-report.md`。
未启动v7或完整集、未暂存/提交/推送。验证实数及残余限制见I2报告。
