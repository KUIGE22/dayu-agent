# 任务27 I1：执行器产出点的运行内可信来源

2026-11-26。已实现执行器来源登记与严格正文消费的无扩展闭域，**没有放宽既有 fail-closed**。49项原 SQL 只做静态结算，累计可通过 **5/49**，拒绝44；FuncCall新增 **0/23**，关系类新增 **0/14**。本轮未执行49份原 CREATE 或安装其前驱，未启动 dependency-closed v7 或完整集。

## 动机与同源依据

已读 predecessors、provenance、i0-2、calls、relational 报告，并追查 prefix/runtime/dependency-closed 的实际产出点。问题成立：旧 entries 报告与 completed 集合没有可传给正文的对象来源能力，端点目录恢复不代表期间未替换。本次在真实类型验后与 completed.add 的相同受控流程建立来源，不用历史 JSON 补签。

## 登记与生命周期

- 每根真实独占 SQLAlchemy/psycopg连接建立 `ProvenanceRegistry`，绑定物理连接、backend、顶层 xid 和 SQLAlchemy 根事务身份；固定图深拷贝仅来自已验证的执行器输入。
- `_execute_and_record` / 原子递归组验后得到的完整 catalog 后像直接交账本，报告仍仅存观测摘要。登记包含 `(classid,objid,objsubid)`、PG精确签名、完整行、owner、ACL、本地与共享双向依赖、源SHA、创建步骤和受控序号。关系另比对完整属性/约束/策略/规则/索引行。
- `begin_step` 校验来源摘要并重核旧版本；真实类型验后 `verified_after` 暂存新地址；只有 `completed.add` 同一控制点才 `complete_step` 签发。没有验后、错步骤或未完成转移拒绝。
- 每个下一步重核并推进状态序号。后续 owner/ACL/签名/依赖/列漂移撤销旧版本，不凭新目录静默刷新其创建权威；失效记录不因目录恢复而复活。
- **任意子事务回滚保守撤销全部登记**，而不只撤销子事务新对象。SQLAlchemy保存点回滚监听与正文原驱动探针finally显式失效同时覆盖；根提交/回滚/异常永久撤销。原驱动结束根即使绕过事件，消费端根身份/事务状态检查仍拒绝。
- 运行私有 HMAC 覆盖完整登记；字典污染即使保留真实OID也拒绝。密钥仅在内存，不写报告、不导出、不打印。没有从报告/JSON恢复登记的接口。
- 正文统一接收 `q60_body_contract.TrustedPredecessors` 只读协议；实现身份检查拒绝字典、自签协议及子类冒充。消费必须同时满足对象引用图边、已完成创建步骤、有效序号/认证码、当前地址和完整影像、同一物理连接/根事务。普通 requires 顺序边不替代对象引用证据。

这是受信宿主独占执行路径的能力与生命周期治理，**不是允许任意外部 Python 代码持有原连接后仍可监控所有数据库历史的沙箱**。没有给外部JSON、独立连接或历史报告认证入口；不能把本结果外推为不受控原驱动任意DDL的审计能力。

## 正文绑定与保留拒绝

新增 `q60_body_trusted.py`，冻结 calls/relational/PG分析实现保持原字节。

- 调用：只新增 schema限定、普通SQL整数/布尔单标量用户函数；在CREATE前认证所有同名候选，PG原validator裁定实际funcid。逐字段核对实际签名、源位置、参数/常量、权限、默认/变参/集合/多态/支持回调、结果与同型返回；不执行正文。
- 关系：只新增 ONLY 单普通表的整数/布尔列投影；真实relid、完整属性、VAR列号/类型/typmod/collation、目标来源、完整SELECT权限位图、FROM/RTE映射逐项核对。RLS/FORCE/view/rules、继承/分区、一般重写与返回转换仍拒绝。原树与重写须全树等价；只提供实际PARSE/REWRITE路径，不虚构SHADOW/ASSIGNMENT证据。
- 执行器在原文执行前显式把本根来源能力传给正文接口；该前检只增加门禁。之后仍执行原类型/正文验后守卫，**没有以局部可信来源证明旁路旧guard**，所以不能宣称合成局部正文成功等于正式分派已解锁。
- 对原子递归组保存真实验后产出，但其组身份不能冒充图上的普通成员创建步骤，未证明的普通前驱消费仍拒绝。任意后续依赖变化也可能保守撤销来源；本次优先保持严格口径。

## 49项静态重新结算

逐项只读重放 v6 固定原文：**49/49 SHA相等**。本轮五个JSONB原件的可通过结论沿用冻结I0-2证明，没有把合成测试当成其新实库通过。其余项独立ABI/语法门禁依然拒绝；可信来源没有自动解决复合类型、变参/多态、TABLE、运算符或一般重写。

| 互斥类别 | 数量 | 累计可通过 | 本轮新增 |
|---|---:|---:|---:|
| JSONB显式字面量 | 5 | 5 | 0 |
| FuncCall | 23 | 0 | 0 |
| 关系/重写/RLS或多语句 | 14 | 0 | 0 |
| A_Expr | 3 | 0 | 0 |
| InsertStmt / BooleanTest / 多列 / SubLink | 各1 | 0 | 0 |
| 合计 | 49 | 5 | 0 |

逐项独立拒绝依据与SHA如下；机器回执：`workspace/tmp/q60-task27/static-verification.json`。

| ID | 类别 | 静态结论与独立阻断 | 原文 SHA256 |
|---|---|---|---|
| a073:s0004 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `0d9a29466315756ae8097017afb3ecd1deef663c6324ab38261c6311b3eec7fa` |
| a075:s0015 | 未证 SQL 语句 InsertStmt | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.void | `1a6c4dc921e423cba58dc9c13a1070833725a4baab8d790cacf0b0cc0a64401e` |
| a083:s0003 | JSONB字面量 | 保留可通过：保留I0-2闭域证明；I1不改变该路径 | `189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb` |
| a085:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` |
| a086:s0003 | JSONB字面量 | 保留可通过：保留I0-2闭域证明；I1不改变该路径 | `b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71` |
| a090:s0003 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `914712911b3e1cb2dde41c60e5550161113956e8d20019fc7f4e733acb16adcc` |
| a097:s0003 | JSONB字面量 | 保留可通过：保留I0-2闭域证明；I1不改变该路径 | `dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130` |
| a101:s0002 | 未证明源节点 A_Expr | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `60d89ff874b3c777b1fdf53c2bcc24c06a19592214282063862828086c868185` |
| a105:s0003 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.json | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` |
| a110:s0001 | JSONB字面量 | 保留可通过：保留I0-2闭域证明；I1不改变该路径 | `7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e` |
| a113:s0003 | JSONB字面量 | 保留可通过：保留I0-2闭域证明；I1不改变该路径 | `2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52` |
| a118:s0002 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：dayu_platform.shadow_projection_receipts | `9b95079bbdd2c34f5d1a0b51c950a72bd88c03786a935a1c6dc5ec126fa55549` |
| a101:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` |
| a102:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` |
| a073:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` |
| a027:s0002 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` |
| a068:s0011 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` |
| a071:s0001 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `bba246a24728c2f432647f7546c0da8c38ceb147832838c6f63637760f53a4cc` |
| a072:s0005 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` |
| a078:s0003 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` |
| a105:s0005 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` |
| a106:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` |
| a112:s0011 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` |
| a140:s0003 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` |
| a105:s0004 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.uuid | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` |
| a105:s0006 | 未证明源节点 BooleanTest | 拒绝：I1仍拒绝非闭域输入：dayu_platform.ledger_integrity_incident_verifier_receipts | `69f08251dd86e85accdbd0cfdc6444bb60f0edeed4b3577372784fca1453ffd9` |
| a132:s0025 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：dayu_platform.ledger_integrity_incident_verifier_receipts | `27130df973f2714fc2d7aa644bfbe4b1d6ba980c37191cd4a158c0298926ba62` |
| a105:s0007 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `772186575b35b2085f3a537fe56c19a9af2d1226fb90e8df92cc318b8dfa4086` |
| a034:s0001 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bytea | `65f06350c787865914d1c95d8d61ea8051fb9d7b2e95e721d54105597a98a4fb` |
| a035:s0001 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `78bb88d017dbe91c1d16832a3a8cd684b13311d2a4dfb85a7c2f2b937763a0c9` |
| a041:s0005 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `69c1c6e56be1ffc96e449cb8db0c88e9b395b0761967842faa1ef520560fc8ba` |
| a044:s0003 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.json | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` |
| a047:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` |
| a047:s0002 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` |
| a047:s0003 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` |
| a047:s0004 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.json | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` |
| a052:s0004 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `24c5009b0628365c232d668f479e8c4f1853429dc8121951c3ccb1ba5a372ae6` |
| a059:s0001 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` |
| a057:s0006 | 多列返回描述不在标量闭域 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `67099249b3bd1ea1ddb4ceef5ee2406c718cf0403795810428e4866b4fc150bb` |
| a059:s0002 | 未证明源节点 A_Expr | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `baf6bbf8f8173d3c6847f6e28e5eafe93d935dfcf5b650f2a12de723dfdbb415` |
| a053:s0001 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bytea | `d00ddefb0c5708a3241b099a78c3c54e8989adaba154fa7cd77d6130ac0b2df6` |
| a057:s0003 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.jsonb | `4e5b2634811fb83b3d5df4d15ff13d92a648c1f542a3bf09f4aa46e39c7a017a` |
| a059:s0004 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bpchar | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` |
| a061:s0004 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.json | `cdaf61685077f4f1f9a21d040ee7d779a872e043252edd0458a3df3b6f28a7b4` |
| a061:s0005 | 未证明源节点 A_Expr | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.text | `e41ee8f16e8d7a9e6d8e70868207e6b34ae7b22c0f5477143e60c05ed02c191b` |
| a050:s0003 | 关系/重写/RLS或多语句 | 拒绝：I1仍拒绝SETOF/TABLE返回描述 | `9c18618e1a30265d0f9ab383b14dee70f5e0c3909f3693d05587b6335daac2a3` |
| a123:s0011 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.bytea | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` |
| a123:s0013 | 未证明源节点 SubLink | 拒绝：I1仍拒绝非闭域输入：uuid,uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar | `5ba816f08e9a2df60d14423212ca90fcf6797ccf466a044024b4cc906565e802` |
| a127:s0009 | FuncCall | 拒绝：I1仍拒绝非整数/布尔单标量返回：pg_catalog.uuid | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` |

## v5 与冻结资产

- 新报告：`docs/plans/q60-formal-20261125/runtime-obligations-v5.json`，**4202177 bytes**，SHA256 **`c2ac68683a8f492cd77d278e924ca91fff2ee3275927ba5aee8100255ee0feb4`**。
- 说明：同目录 `runtime-obligations-v5-README.md`；独立信任根 `utils/q60_obligations_v5_pins.py`。v5明确逐项列出7份来源后继/新增pin，其余v4输入pin不变；audit自身纳入pin，避免自摘要循环。
- v1–v4 JSON/README原字节分别核验，保留767义务、4 extension、13 replacement、25 ACL、13 generated及全部check_contracts/源重放/二次读回/拒绝条件；runtime_verified_steps=0、not_run、installable=false不变。
- 所有改动的既有测试逐项“改前→改后→为什么不更宽”见v5 README，包括v4历史固定、v5当前pin、v4变异分派及未知版本样本移到5。原负断言不删除，v4字节变异新增覆盖。

## 验证实数

- 最终定向回归 **232 passed in 65.76s**：192项纯测试、40项本轮自建PG16.14测试，包含真实prefix/runtime/类型验后产出和两类对抗条件。原calls/relational及冻结契约纯测试同时回归。
- 新模块行覆盖率：registry **169/173 = 97.69%**；trusted正文 **205/211 = 97.16%**，均高于80%。未覆盖分支为非预期根身份突变、部分非目标源早退/嵌套结构等；未把覆盖率当完整语义证明。
- 修改/新增的11份Python实现与测试定向pyright：**0 errors / 0 warnings / 0 informations**。
- 另外实际执行全仓pyright：**305 errors / 0 warnings / 0 informations**，诊断全部位于本任务写集之外（Host/Service/O20等其它会话与依赖缺口）。因此**不宣称全仓pyright为0或任务全部验收条件已满足**；没有越界修其它会话文件，也没有改配置/ignore绕过。日志 `workspace/tmp/q60-task27/pyright.txt` 与 `pyright-targeted.txt`。
- 只有pytest既存asyncio fixture scope弃用提示；无本任务测试失败残留。最终测试/coverage日志为 `final-tests.txt`、`coverage.json`。
- 容器只用本轮 `q60-task27-*`、`postgres:16.14-bookworm --network none`，实读160014；无端口发布/宿主挂载，结束删除容器及匿名卷。项目数据库未连接，正式安装/ACL运行验收未执行。

## 本任务写集

实现：
- `utils/q60_provenance_registry.py`（新）、`utils/q60_body_trusted.py`（新）、`utils/q60_obligations_v5_pins.py`（新）。
- `utils/q60_body_contract.py`、`utils/q60_order_runtime.py`、`utils/run_q60_ordered_prefix.py`、`utils/run_q60_dependency_closed.py`、`utils/audit_q60_pending_obligations.py`。

测试与文档：
- `tests/cli/workspace_migrations/test_q60_provenance_registry.py`（新）、`tests/integration/investment/test_b0_q60_provenance_registry.py`（新）、`tests/cli/workspace_migrations/test_q60_pending_obligations.py`、`tests/README.md`。
- v5 JSON/README与本报告；临时回执均在 `workspace/tmp/q60-task27/`。

不修改固定SQL/F0/ACL/原writers、v1–v6、runtime-obligations-v1–v4、`q60_pl_*`、另会话o20_profile_schema/human_session及`test_b0_preal_install_draft.py`；不暂存/提交/推送。最终逐文件比较见 `workspace/tmp/q60-task27/final-verification.json`。

没有为通过原44项而放宽任何门禁；不存在“已放宽才能通过”的交付。主要未覆盖项是复杂ABI/一般语义与正式执行闭包；全仓类型检查仍未清零，故这不是完整安装或全仓验收PASS。
