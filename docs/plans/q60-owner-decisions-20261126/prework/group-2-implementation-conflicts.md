# 第 2 组离线前置材料（窗口 E）

本文件为窗口 E 的离线前置设计，不执行 SQL，不解除 blocked，不签发正式安装。分类互斥：“可先证明”表示可以准备进入隔离真实 PG 证据阶段，仍需锁、真实 F0/0010/I 与 M3 准入及完整依赖；“需逐项证据”表示先补闭包/来源或顺序证据；“继续阻断”表示不得凭此次裁定自动选版或执行。全部真实 PG 状态为未核实。installable=false、live_acl_verified=false 保持。

## 复算方法与输入 pin

从两个报告的 blocked 逐项取 static_issues[*].issues 并集；第 1 组取含 unparsed，第 2 组取含 implementation_conflict。断言每项 members=[id]、reason=static_unresolved、validation_status=not_run。按 id 联接正文图 steps 与活动策略 steps，核 source == source_reference；selector 为 UTF-8 原字节半开区间 [start,end)，不是字符区间。source 以 ../ 起始时相对工作树父目录归档，否则相对工作树根。逐项验证整资产长度、asset_sha256，再验证切片 sha256。以下 57 步全部完成此字节核验。两个报告 blocked 完全相等，共 118 条；本组互斥筛选不会把 guard DO 与函数重复计数。

可复算筛选表达式：`[r for r in report["blocked"] if tag in {x for s in r["static_issues"] for x in s["issues"]}]`；再用 `hashlib.sha256(raw[start:end]).hexdigest()` 与原件 pin 对照。本文不重新执行历史图生成器，历史 body 字节是否可重现未核实。

- `docs/plans/q60-formal-20261125/dependency-closed-run-v5.json` SHA-256 `5ec10de3bf14d1a9aa8d3dffbbea84ce504d00f9ed40da1e82ea3c02ef61cbef`。
- `docs/plans/q60-formal-20261125/dependency-closed-run-v6.json` SHA-256 `ecceed31ebbac60547a525162006757117ae2006ebbeacef1f4b70e8110c4c16`。
- `docs/plans/q60-formal-20261125/body-order-f0-provided-v1.json` SHA-256 `c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680`。
- `docs/plans/q60-formal-20261125/install-order-f0-provided-v1.json` SHA-256 `21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8`。
- `docs/plans/q60-formal-20261125/implementation-conflicts-v2.json` SHA-256 `904ca1092fc7d0d3ce6e9312e49882730b058b223579cdc1604f82043ea807ea`。
- `docs/plans/q60-formal-20261125/runtime-obligations-v3.json` SHA-256 `596fe83c1031351e2fb0646ad59eb2ded5e5a93ffb258e2a8301a16957cd40cb`。

当前正文图 SHA 与 taskA README 所记 `c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680` 一致。v5 运行绑定 `1fe6416b59d392ec6e6ff555f9db009646bc0efb61b55cfee1b846a85ac1bcf8`；v6 运行绑定 `17dd19d71cc9a95f2ad447139f6a5bf919aed4c653994ce87fe8739c54a2c452`。均不可把当前图核数直接称为历史运行输入的字节重现；差异来源未核实。taskA 的 45/12 数目与当前两报告一致。guard 已有条件裁定优先于“其余四组原基线优先”，不是此次新授权任选 guard 版本。

## 逐项清单与处置

### a000:s1436 — 继续阻断

- 对象：`function:dayu_platform.check_pg_retained_nested_closed_document_v1(pg_catalog.json,pg_catalog.json)`；原问题：`implementation_conflict`。
- 原资产：`../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql`；selector `[1965746,1967036)`。
- 整资产 SHA-256：`2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`；SQL SHA-256：`e41d26230840ef6ea4d8d415bf044240310578c1e72e2b95de974901d1e5b855`；两者读回一致。
- 处置：后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a000:s0153", "a000:s1048", "a000:s1063", "a000:s1258", "a000:s1308"]`。
### a006:s0007 — 继续阻断

- 对象：`function:dayu_platform.check_pg_retained_nested_closed_document_v1(pg_catalog.json,pg_catalog.json)`；原问题：`replacement,implementation_conflict`。
- 原资产：`../full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027/install.sql`；selector `[494913,496693)`。
- 整资产 SHA-256：`4df6a36642489401f19cb50841a4422c3e8c060e867d2660ea9f48062a84dd92`；SQL SHA-256：`9677d70f52f40d07c5b40d8213d8b4af49ed6308e8b37cad6033ff36e06db9c7`；两者读回一致。
- 处置：后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a006:s0004", "a000:s0153", "a000:s1048", "a000:s1063", "a000:s1258", "a000:s1308", "a000:s1436"]`。
### a083:s0012 — 需逐项证据

- 对象：`function:dayu_platform._guard_bounded_brief_rows_v1()`；原问题：`implementation_conflict`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql`；selector `[5659,6937)`。
- 整资产 SHA-256：`aec1a7c84ba4568862952019d5a166a70e341a6571f74a16ad18231db5acfb31`；SQL SHA-256：`eee132e3b2641da3abad9e9f9fc7a6dd7f52957518c2e96cbb71a1146cc49afc`；两者读回一致。
- 处置：沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0070", "a083:s0021"]`。
### a000:s1860 — 可先证明

- 对象：`function:dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)`；原问题：`implementation_conflict`。
- 原资产：`../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql`；selector `[2721290,2728363)`。
- 整资产 SHA-256：`2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`；SQL SHA-256：`f73350befe685870a6cba1643ee9174c418f2716eb3ce8e5ddfe94658c19453c`；两者读回一致。
- 处置：原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0017", "a015:p0076", "a000:s1481", "a000:s1661", "a000:s1791", "a000:s1794", "a000:s1836"]`。
### a025:s0001 — 继续阻断

- 对象：`function:dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/o44-replay-successor-20261114/06-O44-complete-proposed.sql`；selector `[0,6944)`。
- 整资产 SHA-256：`1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b`；SQL SHA-256：`c21eceedb0a3880ad0c6a0a1a38ef9f0ecb77e572cfab8abcea4c7c025c78fdc`；两者读回一致。
- 处置：后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0017", "a015:p0076", "a000:s1481", "a000:s1661", "a000:s1791", "a000:s1794", "a000:s1836", "a000:s1860"]`。
### a000:s1863 — 可先证明

- 对象：`function:dayu_platform._append_shadow_projection_receipt_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)`；原问题：`implementation_conflict`。
- 原资产：`../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql`；selector `[2728754,2749137)`。
- 整资产 SHA-256：`2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`；SQL SHA-256：`a56114c877eed4e83a2963f3663e93b110410bb74b9d798375c0dc9929002d36`；两者读回一致。
- 处置：原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0017", "a015:p0019", "a015:p0020", "a015:p0068", "a015:p0076", "a000:s1481", "a000:s1661", "a000:s1791", "a000:s1794", "a000:s1821", "a000:s1836", "a000:s1860"]`。
### a025:s0004 — 继续阻断

- 对象：`function:dayu_platform._append_shadow_projection_receipt_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/o44-replay-successor-20261114/06-O44-complete-proposed.sql`；selector `[7334,30627)`。
- 整资产 SHA-256：`1e03ca992ec2db4f431d9ab5941234fe034f7e8261cf6684d847c09a8abc574b`；SQL SHA-256：`d8a7b14d608664de20763e89662b50d9bb60ddbc3c73053a31c20e5a5001b8ae`；两者读回一致。
- 处置：后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0017", "a015:p0019", "a015:p0020", "a015:p0068", "a015:p0076", "a000:s1481", "a000:s1661", "a000:s1791", "a000:s1794", "a000:s1821", "a000:s1836", "a000:s1860", "a000:s1863"]`。
### a086:s0033 — 需逐项证据

- 对象：`function:dayu_platform._guard_bounded_brief_rows_v1()`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-eligible-pause.sql`；selector `[32698,34582)`。
- 整资产 SHA-256：`eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd`；SQL SHA-256：`e2dc30f37a9ea806300d4fdd8e30b1a3657c7625df96ab39c970d8e61573875a`；两者读回一致。
- 处置：沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0070", "a083:s0012", "a083:s0021", "a086:s0013", "a086:s0015"]`。
### a097:s0031 — 需逐项证据

- 对象：`function:dayu_platform._guard_bounded_brief_rows_v1()`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause.sql`；selector `[28808,31192)`。
- 整资产 SHA-256：`4b77dc8dd7ce22667f55d58b6f94d5c2079283cae1c63246897e0b9f7e167889`；SQL SHA-256：`93ad04bf084eedcd8105a6be58813fe0295842a1833236bbef7c3a6a0cce0459`；两者读回一致。
- 处置：沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0070", "a083:s0012", "a083:s0021", "a086:s0013", "a086:s0015", "a097:s0013", "a097:s0014"]`。
### a113:s0031 — 需逐项证据

- 对象：`function:dayu_platform._guard_bounded_brief_rows_v1()`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-human-brief-incident-pause.sql`；selector `[47488,50177)`。
- 整资产 SHA-256：`505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b`；SQL SHA-256：`e3ea838d917a8794744e3849acfa73269ca59df916989c44aa89bebabe9b46fc`；两者读回一致。
- 处置：沿既有条件 guard 链；须完整 DO、紧邻前像、ABI、触发器/配对绑定及真实回滚。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0070", "a083:s0012", "a083:s0021", "a086:s0013", "a086:s0015", "a097:s0013", "a097:s0014", "a113:s0014"]`。
### a021:s0001 — 可先证明

- 对象：`function:dayu_shadow_execution.execute_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)`；原问题：`implementation_conflict`。
- 原资产：`../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/005_execution.sql`；selector `[0,5583)`。
- 整资产 SHA-256：`bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b`；SQL SHA-256：`ff4803422bef3e170377293cc04c744a58d88e8193346f5e07e683aec8f6033f`；两者读回一致。
- 处置：原基线候选，先证明调用者闭包与原权限；不等于已选有效实现。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0001", "a017:s0005", "a017:s0009", "a018:s0001", "a018:s0004", "a019:s0001", "a019:s0003", "a020:s0002", "a021:s0002", "a049:s0008"]`。
### a119:s0006 — 继续阻断

- 对象：`function:dayu_shadow_execution.execute_request_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)`；原问题：`replacement,implementation_conflict`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/post-lock-buy-preflight.sql`；selector `[5762,7695)`。
- 整资产 SHA-256：`4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d`；SQL SHA-256：`8c23437e64d243b3a3dccc847981eed05b4f5dae09f9610eada3c5283c411ba7`；两者读回一致。
- 处置：后继须单组说明必要性并独立签发；retained 两版均不得擅选，原件目录规格等价不证明真实目录。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0001", "a017:s0005", "a017:s0009", "a021:s0001", "a021:s0002", "a049:s0008", "a119:s0001"]`。

## 后续真实 PG 证据与拒绝用例设计

每一条均在独立测试库中使用原迁移锁与单根事务，先验证真实 F0/0010/I、M3 和 requires 全部满足，执行固定字节，读回对象 OID/绑定、完整正文、ABI、owner/ACL、角色属性/成员、触发器 enabled/deferrable、数据及目录差集。正例、错误语义负例、失败整根回滚缺一不可。任何异常后禁止继续，验证原目录摘要恢复、无遗留角色/对象/数据，并保护原 writers 字节与权限。以下是待实现设计，没有执行结果。

| 输入变异 | 期望 SQLSTATE / message | 防错放行目的 |
| --- | --- | --- |
| guard 从 base 直接跳 threshold，或 threshold 前仍是 base | 55000 / Q60_FUNCTION_IMPLEMENTATION_CONFLICT（验前像契约；真实映射待验证） | 原 DO 接受集合不能代替 owner 严格紧邻集合 |
| guard ABI 漂移、错 OID/owner、SECURITY DEFINER、触发器或 pairing guard 错绑 | 原 DO 固定 original_sqlstate/original_error；其余冲突 fail closed，具体映射未核实 | 完整执行原断言，不能只比正文摘要 |
| O44 text/UTF8 与 bytea seed 变异、NULL kind | 对照两原件的原 RAISE 消息/SQLSTATE；未核实者不得签发 | 证明必要性及经济计划语义差异 |
| projection 重放头错、genesis 错、LOT/RESERVATION 锚错 | 原函数应拒绝或行为差异被显式记录；具体 SQLSTATE/message 未核实 | 相同 INSERT 尾段不等于整个函数等价 |
| execute Job/attempt/lease/token 任一错、过期授权、helper 权限多授 PUBLIC | 原鉴权拒绝；具体 SQLSTATE/message 未核实 | 防止外提 helper 丢失鉴权或私有 producer 权限 |
| retained 缺 threshold schema/checker、同名错绑定或 body SHA 错 | 原 metadata 断言/当前冲突门禁拒绝，原件具体消息待核实 | 不把声明 ABI 等价当实际目录与调用闭包等价 |

完整 guard 顺序：`a083:s0012 → a086:s0032 → a086:s0033 → a097:s0030 → a097:s0031 → a113:s0030 → a113:s0031`；三个 DO 属第 1 组，不计入本组 12 步。保留原 DO 55000 消息与完整检查；从 implementation-conflicts-v2.json 的 barrier_contract.guard_upgrade_chain 读取每步 create/verify_do、original_error、original_sqlstate、授权前驱 prosrc SHA、ABI SHA。retained 的 a006:s0003/s0008 只作冻结目录原证，前者原图排除且约束全历史目录，不能搬入当前正式库。后继逐组提交必要性、before/after、完整 caller/依赖闭包和最小权限差集，未经签发继续阻断。

## 现有文件、pin 与重算边界

本次只新建本文，不修改上述输入或任何源码。后续可能涉及的原件已逐步列全；运行机制参考 utils/q60_unparsed_control.py、utils/audit_q60_unparsed_surgery.py、utils/q60_surgery_post_create.py、utils/audit_q60_implementation_conflicts.py、utils/q60_guard_upgrade.py、utils/q60_dependency_closure.py。它们仅是后续评估入口，本任务没有修改授权。原图、策略、生成器 pin、实现裁定、原资产、handler、selector、owner/ACL 或依赖边任一改变，均使依赖此输入的报告需要重算；必须新建 runtime-obligations-v4.json 及新版本关联报告，不得覆盖 runtime-obligations-v3.json 或已封存 v1–v6。固定 SQL/F0/ACL/原 writers 不改；o20_profile_schema、human_session 和 test_b0_preal_install_draft.py 不触及。CREATE SCHEMA 五步与 a068:s0031 首错不在本组授权范围。

分类计数：可先证明 3 / 需逐项证据 4 / 继续阻断 5。
