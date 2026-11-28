# 任务28 I2：正文入口消费运行内来源登记

2026-11-26。接线完成，原语义门禁和正式分派保持；最终定向测试 **238 passed**。
49份原SQL重新静态结算 **5/49**，拒绝44；FuncCall解锁 **0/23**、关系解锁 **0/14**。
未启动 dependency-closed v7 或完整集、未暂存/提交/推送。

## 接线与严格边界

- `q60_body_calls.analyze_sql_body` 和 `q60_body_relational.analyze_sql_body` 接收 `TrustedPredecessors` 及消费者步骤。
  `q60_body_pg_analysis_2` 提供共享的同物理连接/根与实际地址认证，且标量入口可显式复核能力。
  登记来自真实 runtime/prefix 类型验后产出，消费者不能从 JSON、字典、receipt或直接构造前驱取得权威。
- 调用在CREATE前逐候选认证，PG分析后核实际funcid、签名、参数、源映射与同型返回；系统对象仍核固定bootstrap全行。
  用户调用沿用现有整数/布尔ABI、特殊调用拒绝、完整树重写相等和逐节点绑定检查。
- 物理关系只增加经登记认证的限定 ONLY 单普通表整数列投影，保留关系列、权限位图、RLS/规则/继承拒绝，
  原CREATE与独立PREPARE两阶段完整树同源比较、返回同型和原全部派生关系闭域。
- ONLY原始AST在protobuf JSON省略false，旧utility模型误补true。本轮补精确 `inh=false`，未忽略任何字段，
  完整notice字节相等断言保留；普通继承读取负例仍拒绝。这是精确建模修正，不靠降低fail-closed通过。
- 探针保存点回滚前保守撤销全部登记。PG失败清理使用已持有的账本，避免在INERROR中重新认证阻塞回滚；原生错误传播。
- `q60_post_create.py` 分派和默认拒绝原字节不变，正式新增放行 **0**。

## 实库与单元验证

最终 **238 passed in 68.84s**；其中新专属PG文件58项，均在同一个自建 `postgres:16.14-bookworm --network none` 容器中运行。
每轮开发验证的容器均自行建立并finally清理，无端口发布/宿主挂载，不使用项目库。
最终无本任务容器残留；没有运行原44份拒绝SQL或其前驱。

两类均有真实执行器验后登记正例，以及公共正文入口的失效、子事务回滚、无图边、未来步骤、
OID/地址/owner/ACL漂移、伪造字典、直接构造前驱、绕过登记反例。另核根结束不可复活、
自签协议拒绝、语义未实现仍拒绝、PG原生错误回滚和撤销。
在同容器复用原五份JSONB、14组派生关系、6组系统重载/转换链的实库断言；未修改原测试预期。

| 被测模块 | 实际覆盖行 / 语句 | 覆盖率 |
|---|---:|---:|
| q60_body_calls | 316/318 | 99.37% |
| q60_body_relational | 546/546 | 100.00% |
| q60_body_pg_analysis_2 | 715/748 | 95.59% |
| q60_runtime_obligations_v6 | 101/113 | 89.38% |

修改/新增7份Python文件的定向pyright：**0 errors, 0 warnings**。
全仓pyright：**305 errors, 0 warnings**，位于本任务未修改的文件；与任务27全仓日志逐字节相同，未新增/扩散。
因此不能把全仓声称为“pyright 0错误”；按“不碰其他会话写集”限制未修改这些既有错误。
日志：`workspace/tmp/q60-task28/{final-tests.txt,coverage.json,pyright-targeted.txt,pyright.txt,v6-validation.txt}`。

## 49项静态结算及残余原因

| 首门禁类别 | 总数 | 累计可通过 | 本轮解锁 |
|---|---:|---:|---:|
| 显式JSONB字面量 | 5 | 5 | 0 |
| FuncCall | 23 | 0 | 0 |
| 关系/重写/RLS或多语句 | 14 | 0 | 0 |
| A_Expr | 3 | 0 | 0 |
| InsertStmt | 1 | 0 | 0 |
| BooleanTest | 1 | 0 | 0 |
| 多列目标 | 1 | 0 | 0 |
| SubLink | 1 | 0 | 0 |
| 合计 | 49 | 5 | 0 |

49/49 SHA与I0-2逐项基线一致。44项都有独立的“语义未实现”阻断：
**34项非整数/布尔单标量返回、8项SETOF/TABLE、2项非闭域输入**。
“仅因来源不可证而拒绝”计0；但没有执行原44项的真实前驱，所以也没有宣称其来源已认证。
本报告列出每项足以拒绝的独立原因，不宣称枚举了每项所有后续阻断。
5项保留闭域且本轮复跑真实PG，仍仅作静态支持域结算，不升级为正式安装通过。

| ID | 首门禁类别 | 静态结论 / 独立阻断 | 原文 SHA256 |
|---|---|---|---|
| a073:s0004 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `0d9a29466315756ae8097017afb3ecd1deef663c6324ab38261c6311b3eec7fa` |
| a075:s0015 | Q60_I0_2: 未证 SQL 语句 InsertStmt | 语义未实现：非整数/布尔单标量返回 pg_catalog.void | `1a6c4dc921e423cba58dc9c13a1070833725a4baab8d790cacf0b0cc0a64401e` |
| a083:s0003 | JSONB字面量 | 保留可通过 | `189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb` |
| a085:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` |
| a086:s0003 | JSONB字面量 | 保留可通过 | `b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71` |
| a090:s0003 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `914712911b3e1cb2dde41c60e5550161113956e8d20019fc7f4e733acb16adcc` |
| a097:s0003 | JSONB字面量 | 保留可通过 | `dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130` |
| a101:s0002 | Q60_I0_2: 未证明源节点 A_Expr | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `60d89ff874b3c777b1fdf53c2bcc24c06a19592214282063862828086c868185` |
| a105:s0003 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.json | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` |
| a110:s0001 | JSONB字面量 | 保留可通过 | `7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e` |
| a113:s0003 | JSONB字面量 | 保留可通过 | `2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52` |
| a118:s0002 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 dayu_platform.shadow_projection_receipts | `9b95079bbdd2c34f5d1a0b51c950a72bd88c03786a935a1c6dc5ec126fa55549` |
| a101:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` |
| a102:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` |
| a073:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` |
| a027:s0002 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` |
| a068:s0011 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` |
| a071:s0001 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `bba246a24728c2f432647f7546c0da8c38ceb147832838c6f63637760f53a4cc` |
| a072:s0005 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` |
| a078:s0003 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` |
| a105:s0005 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` |
| a106:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` |
| a112:s0011 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` |
| a140:s0003 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` |
| a105:s0004 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.uuid | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` |
| a105:s0006 | Q60_I0_2: 未证明源节点 BooleanTest | 语义未实现：非闭域输入 dayu_platform.ledger_integrity_incident_verifier_receipts | `69f08251dd86e85accdbd0cfdc6444bb60f0edeed4b3577372784fca1453ffd9` |
| a132:s0025 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 dayu_platform.ledger_integrity_incident_verifier_receipts | `27130df973f2714fc2d7aa644bfbe4b1d6ba980c37191cd4a158c0298926ba62` |
| a105:s0007 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `772186575b35b2085f3a537fe56c19a9af2d1226fb90e8df92cc318b8dfa4086` |
| a034:s0001 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 pg_catalog.bytea | `65f06350c787865914d1c95d8d61ea8051fb9d7b2e95e721d54105597a98a4fb` |
| a035:s0001 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `78bb88d017dbe91c1d16832a3a8cd684b13311d2a4dfb85a7c2f2b937763a0c9` |
| a041:s0005 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `69c1c6e56be1ffc96e449cb8db0c88e9b395b0761967842faa1ef520560fc8ba` |
| a044:s0003 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.json | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` |
| a047:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` |
| a047:s0002 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` |
| a047:s0003 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` |
| a047:s0004 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.json | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` |
| a052:s0004 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `24c5009b0628365c232d668f479e8c4f1853429dc8121951c3ccb1ba5a372ae6` |
| a059:s0001 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` |
| a057:s0006 | Q60_I0_2: 多列返回描述不在标量闭域 | 语义未实现：SETOF/TABLE 返回描述 | `67099249b3bd1ea1ddb4ceef5ee2406c718cf0403795810428e4866b4fc150bb` |
| a059:s0002 | Q60_I0_2: 未证明源节点 A_Expr | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `baf6bbf8f8173d3c6847f6e28e5eafe93d935dfcf5b650f2a12de723dfdbb415` |
| a053:s0001 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 pg_catalog.bytea | `d00ddefb0c5708a3241b099a78c3c54e8989adaba154fa7cd77d6130ac0b2df6` |
| a057:s0003 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 pg_catalog.jsonb | `4e5b2634811fb83b3d5df4d15ff13d92a648c1f542a3bf09f4aa46e39c7a017a` |
| a059:s0004 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bpchar | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` |
| a061:s0004 | 关系/重写/RLS或多语句 | 语义未实现：非整数/布尔单标量返回 pg_catalog.json | `cdaf61685077f4f1f9a21d040ee7d779a872e043252edd0458a3df3b6f28a7b4` |
| a061:s0005 | Q60_I0_2: 未证明源节点 A_Expr | 语义未实现：非整数/布尔单标量返回 pg_catalog.text | `e41ee8f16e8d7a9e6d8e70868207e6b34ae7b22c0f5477143e60c05ed02c191b` |
| a050:s0003 | 关系/重写/RLS或多语句 | 语义未实现：SETOF/TABLE 返回描述 | `9c18618e1a30265d0f9ab383b14dee70f5e0c3909f3693d05587b6335daac2a3` |
| a123:s0011 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.bytea | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` |
| a123:s0013 | Q60_I0_2: 未证明源节点 SubLink | 语义未实现：非闭域输入 uuid,uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar | `5ba816f08e9a2df60d14423212ca90fcf6797ccf466a044024b4cc906565e802` |
| a127:s0009 | FuncCall | 语义未实现：非整数/布尔单标量返回 pg_catalog.uuid | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` |

## 版本、测试变化与保护文件

新报告：[runtime-obligations-v6.json](../q60-formal-20261125/runtime-obligations-v6.json)，
**4226414 bytes**，SHA256 **`f26da6a90f4ee13da08d00d015afcc3542fc50c3fdd2a7672c6d9a4178988bc6`**。

独立命令 `python -m utils.q60_runtime_obligations_v6` 已真实重算验证；旧v5入口继续独立有效。
新README：[runtime-obligations-v6-README.md](../q60-formal-20261125/runtime-obligations-v6-README.md)，
列明三份冻结源码改前/改后bytes和SHA，以及每个新增测试的“改前→改后→为什么不更宽”。
**没有修改既有测试文件或其断言**，新增两份I2专属测试；`tests/README.md`同步当前接口/命令和隔离边界。

v1–v5五份JSON与五份README全部保持原字节；post-create、q60_pl_*及被采样的封存运行报告均无漂移。
保护清单在本轮开始采样，收尾全量核对，通过数见 `workspace/tmp/q60-task28/final-verification.json`。
固定SQL/F0/ACL/原writers、其他会话代码不在本任务写集。没有修改v5生成器/旧pins，没有覆盖dependency-closed-run-v6。

仍未覆盖/未验收：44份原文的完整语义和真实前驱运行登记、完整依赖闭包安装、全仓既有305项类型错误。
没有以局部证明或测试数冒充这些验收结果。
