# 第 1 组离线前置材料（窗口 E）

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

### a028:s0001 — 需逐项证据

- 对象：`unresolved:a028:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql`；selector `[0,838)`。
- 整资产 SHA-256：`c7b510e5a48e8efb9ad4b727ba78de7df68d621f2e8508f9f21c255b47d300fe`；SQL SHA-256：`629c71f7f4e6f0dd9e89066d1d9f51eb970cbdb188f2d4dc4e9f5c432cd74dac`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_published_brief_ack_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='PUBLISHED_BRIEF_ACK_OWNER_INVALID'; END IF;
```

### a066:s0001 — 可先证明

- 对象：`unresolved:a066:s0001`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/calibration-confidence-policy.sql`；selector `[0,2145)`。
- 整资产 SHA-256：`1ff7526033df5808d22b966f26144b7cefb2033730bcb31944cded98ba09e52f`；SQL SHA-256：`e0ec1af57e8c6e045f66417bd578205a6c3b4685b55dcfe76ca1473ea6e0b9ed`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：`dayu_platform._m1_new_threshold_semantic_digest_candidate_v1, dayu_platform._rr_t_executionpolicypayloadv1_416b918a, dayu_platform._rr_t_shadow_threshold_policy_body_v1, dayu_platform.check_pg_retained_nested_closed_document_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_CONFIDENCE_INSTALL_DENIED';
OR has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
OR has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
OR has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_CONFIDENCE_Q09_VALIDATOR_UNAVAILABLE';
```

### a069:s0001 — 可先证明

- 对象：`unresolved:a069:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-calendar-grid.sql`；selector `[0,500)`。
- 整资产 SHA-256：`1c471a23740be8fa273fa62899e31bffddf5a7cccba82c01b18e0398e444394e`；SQL SHA-256：`0623b26f3268dada9d086bbfe6e93a423849568e23041ba75c585e44d9eb06ca`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_CALENDAR_INSTALL_DENIED';
```

### a075:s0031 — 继续阻断

- 对象：`unresolved:a075:s0031`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-final.sql`；selector `[47124,49481)`。
- 整资产 SHA-256：`9db2994c871581582a55a367539e4cd877dbd603d5246230dd30562e805fe7ef`；SQL SHA-256：`f444a2a243a1fca007c251ded88caff35f7987aa06256e35693277b24bb491e9`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0014", "a015:p0036", "a015:p0039", "a015:p0041", "a015:p0056", "a015:p0057", "a015:p0058", "a015:p0059", "a015:p0060", "a015:p0061", "a015:p0069"]`。
- 调用名词法线索：`dayu_platform._outcome_final_source_guard_v1, dayu_platform._outcome_final_stage_guard_v1, dayu_shadow_execution._immutable_request_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
EXECUTE format('CREATE TRIGGER outcome_final_stage_guard_v1 BEFORE INSERT ON %s
FOR EACH ROW EXECUTE FUNCTION dayu_platform._outcome_final_stage_guard_v1()',relation);
EXECUTE format('CREATE TRIGGER outcome_final_no_change_v1 BEFORE UPDATE OR DELETE ON %s
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
EXECUTE format('CREATE TRIGGER outcome_final_no_truncate_v1 BEFORE TRUNCATE ON %s
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_stage_guard_v1',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_no_change_v1',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_no_truncate_v1',relation);
EXECUTE format('CREATE TRIGGER outcome_final_source_guard_v1 BEFORE INSERT OR UPDATE OR DELETE ON %s
FOR EACH ROW EXECUTE FUNCTION dayu_platform._outcome_final_source_guard_v1()',relation);
EXECUTE format('CREATE TRIGGER outcome_final_source_no_truncate_v1 BEFORE TRUNCATE ON %s
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_source_guard_v1',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_source_no_truncate_v1',relation);
```

### a077:s0001 — 可先证明

- 对象：`unresolved:a077:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-mark-grid.sql`；selector `[0,474)`。
- 整资产 SHA-256：`52144ac17db289a81e36aba36165076ceeaa5343ee7e31880c087197d2e375c8`；SQL SHA-256：`df4fb99f9ac368f67036df68fcbed704bdccd1b086d3b510c5dd7cfaed3125c6`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_MARK_GRID_INSTALL_DENIED';
```

### a083:s0001 — 可先证明

- 对象：`unresolved:a083:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql`；selector `[0,280)`。
- 整资产 SHA-256：`aec1a7c84ba4568862952019d5a166a70e341a6571f74a16ad18231db5acfb31`；SQL SHA-256：`94cf6c1623247e2528ff0b8b640fbfdaf23e6047051b0c66d258a2a311a9237f`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_bounded_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a086:s0001 — 可先证明

- 对象：`unresolved:a086:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-eligible-pause.sql`；selector `[0,295)`。
- 整资产 SHA-256：`eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd`；SQL SHA-256：`1ccfcc6bf806116a8ef3ef00782d5a0fee5b719fa459e544a04bb0ba5ead1b2b`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_eligible_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a087:s0001 — 可先证明

- 对象：`unresolved:a087:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-external-gate.sql`；selector `[0,270)`。
- 整资产 SHA-256：`70238832260554c74042bfa93181ced7b46f7e1c8987d6db3a4b71b927580d31`；SQL SHA-256：`9ef0b59e641d4d35a78236e5ba3d0f3e994a0efb27ff2bd08c6efcb72750dab0`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_brief_gate_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
```

### a087:s0004 — 需逐项证据

- 对象：`unresolved:a087:s0004`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-external-gate.sql`；selector `[2252,2313)`。
- 整资产 SHA-256：`70238832260554c74042bfa93181ced7b46f7e1c8987d6db3a4b71b927580d31`；SQL SHA-256：`d091675ba41709ab58d07903cb725f75a079b15f3c94e8cdada1c332b0b9ed29`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a087:s0003"]`。
- 调用名词法线索：`dayu_platform._assert_brief_ledger_gate_profile_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql

```

### a097:s0001 — 可先证明

- 对象：`unresolved:a097:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause.sql`；selector `[0,336)`。
- 整资产 SHA-256：`4b77dc8dd7ce22667f55d58b6f94d5c2079283cae1c63246897e0b9f7e167889`；SQL SHA-256：`7eab72081f8070d3c761f9e2210f071ce3f4bc5c0b7cbe4a4bc7c724f8798a07`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_threshold_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a100:s0003 — 继续阻断

- 对象：`unresolved:a100:s0003`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/ineligible-checkpoints.sql`；selector `[359,426)`。
- 整资产 SHA-256：`4f9c8d8d31d677cae08e5e275c7710c7841469f9194a9e5f057ceab7ac7c4c70`；SQL SHA-256：`aeeb9c574430075156224e25a5b2d1c531e943999e42cba047dd05db4f5ef1fe`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE EXTENSION "uuid-ossp" WITH SCHEMA dayu_ineligible_identity;
```

### a102:s0008 — 继续阻断

- 对象：`unresolved:a102:s0008`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/ineligible-treatment-lines.sql`；selector `[13098,13931)`。
- 整资产 SHA-256：`84d607500a08e04becfb27debcd3b7c0c56dad9853518279b8cbc2e86830d45f`；SQL SHA-256：`6df40d62906ce57debc74ea492419943f1455d356ab198f5cc4bac723bc6d13e`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0012", "a015:p0013", "a015:p0014", "a015:p0015", "a015:p0017", "a015:p0024", "a015:p0025"]`。
- 调用名词法线索：`dayu_shadow_execution._immutable_request_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
EXECUTE format('CREATE TRIGGER ineligible_treatment_source_stamp_v1 BEFORE UPDATE OF created_at ON %s
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER ineligible_treatment_source_stamp_v1',relation);
```

### a105:s0001 — 可先证明

- 对象：`unresolved:a105:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/ledger-integrity-t1-publication.sql`；selector `[0,430)`。
- 整资产 SHA-256：`2946b84aea9a5f7fdb2e77062ba71f63b84805992f9cf218f2671f92354153f7`；SQL SHA-256：`f069255099375a657b98c36760a3ac08480a7b7f0bc5479c13056c5e89eca05c`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_staged_q84_publisher NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
```

### a112:s0001 — 可先证明

- 对象：`unresolved:a112:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-history-capacity.sql`；selector `[0,280)`。
- 整资产 SHA-256：`f2a796a0c9a3b695d2f1df8c89bc3e3f3bd9314f34b665a11a48f02ccd9a5a65`；SQL SHA-256：`8150e38ce831d4606216bf548dd7fe6a6008573e24795ff8c5995f2cdce2052a`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_p09_capacity_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a113:s0001 — 可先证明

- 对象：`unresolved:a113:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-human-brief-incident-pause.sql`；selector `[0,227)`。
- 整资产 SHA-256：`505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b`；SQL SHA-256：`3403faa69e6a9d3242aab14fe12220c187797556219bf2cd943a3782f0b57cb0`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_p09_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a114:s0002 — 可先证明

- 对象：`unresolved:a114:s0002`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-o42-brief-input-seal.sql`；selector `[2068,2193)`。
- 整资产 SHA-256：`956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2`；SQL SHA-256：`c710e2f2893f707f3fdece1c75787e7bff21dd1dfc68e51c6115e91a107f0846`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_p09_brief_input_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a114:s0018 — 继续阻断

- 对象：`unresolved:a114:s0018`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-o42-brief-input-seal.sql`；selector `[21652,23120)`。
- 整资产 SHA-256：`956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2`；SQL SHA-256：`85a2ee0e5224403315589ff86811c94c6a720cc5223e577dee3e768e3ee74be9`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
-- 旧触发器函数仍按旧字节执行。旧行的 UPDATE/DELETE 按 OLD 分发。
EXECUTE format('DROP TRIGGER %I ON dayu_platform.%I',legacy_name,relation_name);
('trg_brief_input_insert_legacy','INSERT','NEW.brief_input_version IS DISTINCT FROM 2','_guard_brief_input_seal_v1'),
('trg_brief_input_mutate_legacy','UPDATE OR DELETE','OLD.brief_input_version IS DISTINCT FROM 2','_guard_brief_input_seal_v1'),
('trg_brief_input_insert_v2','INSERT','NEW.brief_input_version = 2','_guard_brief_input_v2'),
('trg_brief_input_mutate_v2','UPDATE OR DELETE','OLD.brief_input_version = 2','_guard_brief_input_v2')
EXECUTE format('CREATE TRIGGER %I BEFORE %s ON dayu_platform.%I FOR EACH ROW WHEN (%s) EXECUTE FUNCTION dayu_platform.%I()',
EXECUTE format('ALTER TABLE dayu_platform.%I ENABLE ALWAYS TRIGGER %I',relation_name,action.trigger_name);
```

### a120:s0001 — 可先证明

- 对象：`unresolved:a120:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/published-brief-read.sql`；selector `[0,227)`。
- 整资产 SHA-256：`ee04388aba05ff1cb1f544fd2a6dc3921cfc02b2d786a722f27bd6a751815c9f`；SQL SHA-256：`3a4aac89f19d57b687dc3d47d11a373588338f2d757bbf33f2e07fe33b00af87`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_published_brief_read_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a122:s0001 — 可先证明

- 对象：`unresolved:a122:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-binding.sql`；selector `[0,437)`。
- 整资产 SHA-256：`0914c3989e5c302e94b6c3e28f965092f4733d6f117a324b2227925bd41363f1`；SQL SHA-256：`43c857faba52ed8c30f681237a6838ef9d0efe5254914bf7c9da4660a5ff8eb4`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：`pg_catalog.current_setting`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_FILL_CONFIG_INSTALL_DENIED';
```

### a123:s0001 — 可先证明

- 对象：`unresolved:a123:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-publisher.sql`；selector `[0,394)`。
- 整资产 SHA-256：`e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c`；SQL SHA-256：`d1da8fcc8bf4d83fb851650b3a29f00fe7b19b87107cda12ca01f475df84ba7d`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0004"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_FILL_PUBLICATION_INSTALL_CONFLICT';
```

### a123:s0002 — 可先证明

- 对象：`unresolved:a123:s0002`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-publisher.sql`；selector `[394,525)`。
- 整资产 SHA-256：`e813419d4c14de975cbb927aca8abc9afd74e9246365090897f10cf2f3174d6c`；SQL SHA-256：`25bbc1ac3a99101b577bb3dc7130fa7e5b252f746f63846dec48b1dbdad22b99`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_shadow_fill_artifact_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a124:s0001 — 可先证明

- 对象：`unresolved:a124:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-release.sql`；selector `[0,489)`。
- 整资产 SHA-256：`b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3`；SQL SHA-256：`ca6b84fbdd0634121cd4e7347a5ef4e8b53acb0c3d7a11b9c47084cd6b57107e`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：`pg_catalog.current_setting`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_FILL_RELEASE_INSTALL_DENIED';
```

### a124:s0002 — 可先证明

- 对象：`unresolved:a124:s0002`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-release.sql`；selector `[489,614)`。
- 整资产 SHA-256：`b2a25ac6a2dd772bc9c887ca304ba9713d8b467f0d5cc52563536239f71fdfb3`；SQL SHA-256：`e9821da49dc80b6d43528b67d0916a14086c5980bc2714d9957fb7fb5c613bc6`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_shadow_fill_publisher
```

### a127:s0001 — 可先证明

- 对象：`unresolved:a127:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-intent.sql`；selector `[0,861)`。
- 整资产 SHA-256：`aeb66654bad25e6c8e2f49b4e4e4be7a287fb20337c4fd7b713af7d5d3a09424`；SQL SHA-256：`2aea6af426c312d466b1647fcab23e02b94d78f465d2eba17b6afa6fb4b8e17b`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0004"]`。
- 调用名词法线索：`pg_catalog.current_setting`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INSTALL_DENIED';
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INSTALL_CONFLICT';
```

### a127:s0002 — 可先证明

- 对象：`unresolved:a127:s0002`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-intent.sql`；selector `[861,989)`。
- 整资产 SHA-256：`aeb66654bad25e6c8e2f49b4e4e4be7a287fb20337c4fd7b713af7d5d3a09424`；SQL SHA-256：`425fe28f9d15587b1fa47ca770f0286180a0eb9c0996b7ba4242653eb0e6b8fc`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_shadow_buy_intent_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
```

### a129:s0001 — 可先证明

- 对象：`unresolved:a129:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-source-approvals.sql`；selector `[0,444)`。
- 整资产 SHA-256：`969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd`；SQL SHA-256：`edb0b59d0f3a07286f03c7283a48c02d99c89b71f94b2eceba379b26ef85646e`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：`pg_catalog.current_setting`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_RELEASE_INSTALL_DENIED';
```

### a132:s0002 — 可先证明

- 对象：`unresolved:a132:s0002`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql`；selector `[1820,1947)`。
- 整资产 SHA-256：`32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5`；SQL SHA-256：`1459689fda751b64b0feaee30c068b3a27fa2f48d27fa7bf623b6078d63b4b98`；两者读回一致。
- 处置：原 CREATE ROLE 候选；核七项受限属性、owner、成员关系、ACL 及角色不存在前像。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009"]`。
- 调用名词法线索：``（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
CREATE ROLE dayu_staged_ledger_incident_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
```

### a132:s0001 — 需逐项证据

- 对象：`unresolved:a132:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql`；selector `[0,1820)`。
- 整资产 SHA-256：`32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5`；SQL SHA-256：`c6ab9e066b21491a95058221c07b93ed9aa4bdd7a1bc8949ec939036188cf8fc`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a011:s0001", "a015:p0082", "a015:p0083", "a015:p0084"]`。
- 调用名词法线索：`dayu_platform.guard_incident_knowledge_exact_one_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_LEDGER_INCIDENT_NATIVE_GUARD_REQUIRED';
```

### a067:s0001 — 可先证明

- 对象：`unresolved:a067:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/calibration-interval-policy.sql`；selector `[0,1414)`。
- 整资产 SHA-256：`165967585761d22f6a5df495855288e7e58a604db519950e12acbf10f511f21e`；SQL SHA-256：`c9c8850b240936562aef698ca2c9f9dbe8270f9f737ec09c3084a6e1913a241d`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a066:s0008"]`。
- 调用名词法线索：`dayu_platform._stage_confidence_partition_parent_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_INTERVAL_INSTALL_DENIED';
AND NOT has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
AND NOT has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
AND NOT has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_INTERVAL_Q09_VALIDATOR_UNAVAILABLE';
```

### a108:s0001 — 继续阻断

- 对象：`unresolved:a108:s0001`；原问题：`unparsed,external_precondition,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-brief-composed-thresholds.sql`；selector `[0,2941)`。
- 整资产 SHA-256：`c39f39bcaad75ad65da25a50dab681a3af93860b0f749e357d2bb27ccddfbefa`；SQL SHA-256：`652044c4cc5ad66583d258d7d6b0c313d85a79c93c3768c16e336632f44458ae`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a098:s0001"]`。
- 调用名词法线索：`dayu_platform._read_brief_scalar_threshold_observations_v2, dayu_platform._read_brief_threshold_observations_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE replace(replace(definition,original,successor),'dayu_platform._read_brief_threshold_observations_v1(p_common dayu_platform.common_outcome_snapshots)',
```

### a086:s0032 — 需逐项证据

- 对象：`unresolved:a086:s0032`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-eligible-pause.sql`；selector `[31032,32698)`。
- 整资产 SHA-256：`eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd`；SQL SHA-256：`1b4724fe161d53d90493c66387b9578036bd6c7fe7a5a6954153895dad067385`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0062", "a015:p0071", "a086:s0004", "a083:s0012", "a083:s0013"]`。
- 调用名词法线索：`dayu_platform._assert_eligible_brief_pause_profile_v2, dayu_platform._guard_bounded_brief_rows_v1, dayu_platform._require_bounded_brief_pair_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
PERFORM dayu_platform._assert_eligible_brief_pause_profile_v2();
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='ELIGIBLE_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
```

### a097:s0030 — 需逐项证据

- 对象：`unresolved:a097:s0030`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause.sql`；selector `[26962,28808)`。
- 整资产 SHA-256：`4b77dc8dd7ce22667f55d58b6f94d5c2079283cae1c63246897e0b9f7e167889`；SQL SHA-256：`c7c457521b20bd7d0ebcc799745c3f6e67ef2bebaa1835ae6d794134aff47b47`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0062", "a015:p0071", "a083:s0012", "a083:s0013", "a097:s0004"]`。
- 调用名词法线索：`dayu_platform._assert_threshold_brief_pause_profile_v3, dayu_platform._guard_bounded_brief_rows_v1, dayu_platform._require_bounded_brief_pair_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
PERFORM dayu_platform._assert_threshold_brief_pause_profile_v3();
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='THRESHOLD_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
```

### a110:s0027 — 继续阻断

- 对象：`unresolved:a110:s0027`；原问题：`unparsed,external_precondition,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql`；selector `[33318,41330)`。
- 整资产 SHA-256：`018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3`；SQL SHA-256：`e46f293d006110cdabbaad08fc83ddaa19ba6624f8f1b1bf69b5341270a078b1`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0062", "a015:p0071", "a083:s0012", "a083:s0013", "a110:s0002"]`。
- 调用名词法线索：`dayu_platform._assert_p09_precedence_profile_v9, dayu_platform._assert_p09_settled_billing_profile_v7, dayu_platform._build_p09_brief_precedence_v9, dayu_platform._guard_bounded_brief_rows_v1, dayu_platform._lock_eligible_brief_pause_input_v2, dayu_platform._require_bounded_brief_pair_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE replace(pg_get_functiondef(prior_guard.oid),prior_guard.prosrc,successor);
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE replace(pg_get_functiondef(deferred_guard.oid),deferred_guard.prosrc,successor);
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE replace(pg_get_functiondef(prior_assertion.oid),prior_assertion.prosrc,successor);
PERFORM dayu_platform._assert_p09_settled_billing_profile_v7();
PERFORM dayu_platform._assert_p09_precedence_profile_v9();
```

### a113:s0030 — 需逐项证据

- 对象：`unresolved:a113:s0030`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-human-brief-incident-pause.sql`；selector `[45802,47488)`。
- 整资产 SHA-256：`505f93b0abda992501fdfbe2282fdc57939e5c4e8d9402fe34013357c5a3577b`；SQL SHA-256：`ab80a922ab297ce58c1330b008870b622485265fc23ae39e2a2deac29e45b3d9`；两者读回一致。
- 处置：ACK 必须证明既有角色真实来源；verify/SELECT 必须证明实际 callee、读目录和严格前像，guard DO 保持紧邻顺序。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0062", "a015:p0071", "a083:s0012", "a083:s0013", "a113:s0004"]`。
- 调用名词法线索：`dayu_platform._assert_p09_brief_pause_profile_v4, dayu_platform._guard_bounded_brief_rows_v1, dayu_platform._require_bounded_brief_pair_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
PERFORM dayu_platform._assert_p09_brief_pause_profile_v4();
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
```

### a043:s0001 — 继续阻断

- 对象：`unresolved:a043:s0001`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/buy-admission-owner-plan.sql`；selector `[0,8381)`。
- 整资产 SHA-256：`83ed50242b7eaaa477ff8c3396a9f4194398eced63eaf63563669405976ec3e9`；SQL SHA-256：`86faa1b64fc5b31283e8cd81068096b38492a361218f823bc3d8916abd6cd6ee`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0009"]`。
- 调用名词法线索：`dayu_shadow_execution._admit_execution_claim_v1, dayu_shadow_execution._read_buy_claim_economic_inputs_v1, dayu_shadow_execution._read_buy_owner_economic_inputs_v1, dayu_shadow_execution._read_locked_buy_funding_v1, dayu_shadow_execution._read_locked_buy_owner_funding_v1, dayu_shadow_execution._recheck_locked_execution_claim_v1, pg_catalog.acldefault, pg_catalog.aclexplode, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.format, pg_catalog.pg_get_function_result, pg_catalog.replace, pg_catalog.sha256, pg_catalog.to_jsonb, pg_catalog.to_regprocedure`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE pg_catalog.format(
'CREATE FUNCTION dayu_shadow_execution.%I(p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint) '
EXECUTE pg_catalog.format('ALTER FUNCTION dayu_shadow_execution.%I%s OWNER TO dayu_platform_function_owner',
EXECUTE pg_catalog.format(
'REVOKE ALL ON FUNCTION dayu_shadow_execution.%I%s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor',
WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
```

### a072:s0015 — 可先证明

- 对象：`unresolved:a072:s0015`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-coverage.sql`；selector `[17981,19546)`。
- 整资产 SHA-256：`5a7d41cb71b7613e8b398701641af43e905185b6c7d36573fc43d951eed40924`；SQL SHA-256：`1506fc5a5dfe276c4ae16cedb6142e8b9fe5fda9e9a8adc21c0507ef1699fa24`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0014", "a015:p0039", "a015:p0041", "a015:p0061", "a075:s0008", "a075:s0018", "a017:s0016"]`。
- 调用名词法线索：`dayu_platform._outcome_final_source_guard_v1, dayu_platform._outcome_final_stage_guard_v1, dayu_shadow_execution._immutable_request_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_INSTALL_PREDECESSOR_INVALID';
```

### a076:s0001 — 可先证明

- 对象：`unresolved:a076:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-held-valuation.sql`；selector `[0,1254)`。
- 整资产 SHA-256：`4c6d39a084b21729e9a0e71f05bc2d80ae08392addfdcd61e18d062fb88c1f99`；SQL SHA-256：`c191bc756c2f781c771cb46b41ab6077618a7720b840b8cfeaa62f7160f56853`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0056", "a075:s0008", "a077:s0020", "a017:s0016"]`。
- 调用名词法线索：`dayu_platform._outcome_final_stage_guard_v1, dayu_platform._read_approved_outcome_mark_grid_v1, dayu_shadow_execution._immutable_request_v1, pg_catalog.count, pg_catalog.current_setting, pg_catalog.to_regprocedure`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_HELD_VALUATION_INSTALL_CONFLICT';
```

### a078:s0001 — 可先证明

- 对象：`unresolved:a078:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/common-outcome-pairs.sql`；selector `[0,1112)`。
- 整资产 SHA-256：`d92603150b92ae8cb8d6a1c891253fa39837ec67b24e211d06e6c73c4a0e6570`；SQL SHA-256：`c093cb99793d8ceb16a4bc7e0a0a7db381a219fc120996d91667b188ef6f14f3`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0058", "a015:p0060", "a075:s0008", "a017:s0016"]`。
- 调用名词法线索：`dayu_platform._outcome_final_stage_guard_v1, dayu_shadow_execution._immutable_request_v1, pg_catalog.count, pg_catalog.current_setting`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_OUTCOME_PAIR_INSTALL_CONFLICT';
```

### a140:s0001 — 可先证明

- 对象：`unresolved:a140:s0001`；原问题：`unparsed`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/unit-outcome-ineligible.sql`；selector `[0,1196)`。
- 整资产 SHA-256：`2163366c89dc9b3b641f2e8c4b7f6f02c5a7a00944f4b33d78e924cae96dbfb8`；SQL SHA-256：`5449a4c4f0e4b30af0e0b6fa0080110450b755b525bf7d38467547ca33261d06`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0058", "a075:s0008", "a103:s0001", "a017:s0016"]`。
- 调用名词法线索：`dayu_platform._ineligible_unit_checkpoint_manifest_v1, dayu_platform._outcome_final_stage_guard_v1, dayu_shadow_execution._immutable_request_v1, pg_catalog.count, pg_catalog.current_setting, pg_catalog.to_regprocedure`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='UNIT_INELIGIBLE_OUTCOME_INSTALL_CONFLICT';
```

### a042:s0001 — 继续阻断

- 对象：`unresolved:a042:s0001`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql`；selector `[0,2291)`。
- 整资产 SHA-256：`97a01fb08bb3dd35f5040076d3ec3dee42f13f7a43d150e42ddbf6069ff7dd66`；SQL SHA-256：`73bd447d88fb7493d8203c6c3c376be58ae441a7d5bc32377854eded45cbf481`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0050", "a050:s0006"]`。
- 调用名词法线索：`dayu_shadow_execution._materialize_buy_owner_checkpoint_v1, dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.format, pg_catalog.replace, pg_catalog.sha256`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
-- 私有 producer 已由原 execute 认证 raw token。从固定六键 Q48 实现仅替换 claim 调用。
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_OWNER_CHECKPOINT_INSTALL_CONFLICT';
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_OWNER_CHECKPOINT_INSTALL_CONFLICT';
EXECUTE pg_catalog.format(
'CREATE FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1('
```

### a121:s0006 — 继续阻断

- 对象：`unresolved:a121:s0006`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-execution-late-claim.sql`；selector `[5665,8478)`。
- 整资产 SHA-256：`8eafe607e420617552c5ac29aa2b8c4105758af837cce7b5043e71474b86686d`；SQL SHA-256：`dfff3a53d7b76e6b32ad5f87bc0042e4bb855625b4dbf2412d2ee3e1c163dc04`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0009", "a119:s0001"]`。
- 调用名词法线索：`dayu_shadow_execution._admit_execution_claim_v1, dayu_shadow_execution._check_execution_claim_v1_internal, pg_catalog.acldefault, pg_catalog.aclexplode, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.pg_get_functiondef, pg_catalog.replace, pg_catalog.sha256, pg_catalog.to_jsonb, pg_catalog.to_regprocedure`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),original.prosrc,$replacement$
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
```

### a125:s0001 — 继续阻断

- 对象：`unresolved:a125:s0001`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/shadow-fill-config-request-hooks.sql`；selector `[0,6648)`。
- 整资产 SHA-256：`3745c9aa84de5c67ccb23ec4384f9747c090233d53b462096c784ba1373a2a52`；SQL SHA-256：`f7ddc0ac818cebc1b47cd5de26608d65106bb34c4d4fa7b589660a30f458511b`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a122:s0005", "a017:s0005", "a017:s0009", "a122:s0034", "a122:s0035"]`。
- 调用名词法线索：`dayu_fill_control._bind_fill_request_config_v1, dayu_fill_control._resolve_fill_request_config_v1, dayu_shadow_execution._produce_proposal_effects_v1, dayu_shadow_execution.execute_request_v1, dayu_shadow_execution.issue_request_v1, dayu_shadow_execution.lookup_request_v1, pg_catalog.acldefault, pg_catalog.aclexplode, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.pg_get_functiondef, pg_catalog.replace, pg_catalog.sha256, pg_catalog.to_jsonb, pg_catalog.to_regprocedure, pg_catalog.to_regtype`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
-- 首次 INSERT 仍由已安装触发器负责。
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
E'\n RETURN NEXT q;\n',E'\n PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n RETURN NEXT q;\n'),
E'\n  RETURN q;\n END IF;\n',E'\n  PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n  RETURN q;\n END IF;\n'),
E'\n PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n c:=dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);\n')
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
WHERE a.grantee=app_oid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
OR a.privilege_type<>'EXECUTE' OR (a.grantee=app_oid AND a.is_grantable)
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
EXECUTE pg_catalog.replace(definition,entry.anchor,entry.augmentation);
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
```

### a114:s0001 — 可先证明

- 对象：`unresolved:a114:s0001`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/p09-o42-brief-input-seal.sql`；selector `[0,2068)`。
- 整资产 SHA-256：`956cd2378a1b921d3ebc6ad532c23fa19ecfe10426a75bd0a5e448b6e7f614b2`；SQL SHA-256：`c77bc8ce67eb86dc4e2b3ac1d09d2be31430ebaf7ba546603d18db8d79b3ef27`；两者读回一致。
- 处置：固定 install 只读模型候选；须逐条件证明调用闭包及零目录/数据差集，不能凭 DO 标签判只读。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a015:p0070", "a090:s0004"]`。
- 调用名词法线索：`dayu_platform._guard_brief_input_seal_v1`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=trigger_name;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='pre-existing V2';
```

### a035:s0008 — 继续阻断

- 对象：`unresolved:a035:s0008`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/buy-admission-deployment-pin.sql`；selector `[27071,30328)`。
- 整资产 SHA-256：`84ea0b25daab6db4bf05d8265f828cd100f37b6ae7bc5e5dbef40d1b9f780d27`；SQL SHA-256：`a8ceaa0122b21aaf63dc8cb78c6ba139bd58d4be64e13c11569a45f83c73d496`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0005", "a021:s0001", "a035:s0002"]`。
- 调用名词法线索：`dayu_fill_control._resolve_fill_request_config_v1, dayu_shadow_execution._assert_deployed_buy_producer_v1, dayu_shadow_execution._verify_buy_producer_deployment_v1, dayu_shadow_execution.execute_request_v1, pg_catalog.aclexplode, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.pg_get_functiondef, pg_catalog.replace, pg_catalog.sha256, pg_catalog.to_jsonb`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
old_call constant text:=E' PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n';
new_call constant text:=E' PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant,p_request);\n';
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
PERFORM dayu_shadow_execution._verify_buy_producer_deployment_v1();
WHERE a.grantee=app_oid AND a.grantor=owner_oid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
WHERE a.grantee NOT IN (owner_oid,app_oid) OR a.grantor<>owner_oid OR a.privilege_type<>'EXECUTE'
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),old_call,new_call);
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
```

### a052:s0011 — 继续阻断

- 对象：`unresolved:a052:s0011`；原问题：`unparsed,reference_scope_unresolved`。
- 原资产：`docs/plans/shadow-execution-owner-20261114/buy-combined-deployment-pin.sql`；selector `[74178,78600)`。
- 整资产 SHA-256：`e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989`；SQL SHA-256：`ddb41f5b6f980ab3e810a98d0f6ea11fdcd2a45d4cc0d3ceed910b1c5a529ad7`；两者读回一致。
- 处置：目录修改/动态派生或尚未建模控制流；必须逐项固定展开动作与允许差集。扩展 a100:s0003 仅验部署前置，不能运行 CREATE EXTENSION。 运行证据未核实。
- 原依赖（不是完成回执）：`["external:original-0010-real-I-and-M3-0009", "a017:s0005", "a021:s0001", "a052:s0005"]`。
- 调用名词法线索：`dayu_shadow_execution._assert_deployed_buy_producer_v1, dayu_shadow_execution._dispatch_deployed_buy_producer_v1, dayu_shadow_execution._produce_proposal_effects_v1, dayu_shadow_execution._verify_buy_combined_deployment_v1, dayu_shadow_execution.execute_request_v1, pg_catalog.aclexplode, pg_catalog.convert_to, pg_catalog.current_setting, pg_catalog.encode, pg_catalog.pg_get_functiondef, pg_catalog.replace, pg_catalog.sha256, pg_catalog.to_jsonb, pg_catalog.to_regprocedure`（非闭包证明，动态 SQL 必须展开）。
- 原文副作用/拒绝线索（保留文本供逐项设计；字符串命中不证明动作实际发生）：

```sql
E' PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant,p_request);\n'
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
PERFORM dayu_shadow_execution._verify_buy_combined_deployment_v1();
WHERE a.grantee=app_oid AND a.grantor=owner_oid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
WHERE a.grantee NOT IN (owner_oid,app_oid) OR a.grantor<>owner_oid OR a.privilege_type<>'EXECUTE'
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),old_call,new_call);
EXECUTE 'SELECT p.* FROM pg_catalog.pg_proc p WHERE p.oid=$1' INTO STRICT installed USING original.oid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
```


## 后续真实 PG 证据与拒绝用例设计

每一条均在独立测试库中使用原迁移锁与单根事务，先验证真实 F0/0010/I、M3 和 requires 全部满足，执行固定字节，读回对象 OID/绑定、完整正文、ABI、owner/ACL、角色属性/成员、触发器 enabled/deferrable、数据及目录差集。正例、错误语义负例、失败整根回滚缺一不可。任何异常后禁止继续，验证原目录摘要恢复、无遗留角色/对象/数据，并保护原 writers 字节与权限。以下是待实现设计，没有执行结果。

| 输入变异 | 期望 SQLSTATE / message | 防错放行目的 |
| --- | --- | --- |
| 任一固定 SQL 更改一字节 | 55000 / Q60_CONTROL_SOURCE_NOT_ALLOWLISTED（当前 control handler） | 不按标签或近似模板收养 |
| 同名角色预建，属性或成员超集；ACK 无来源 | 拒绝；具体 handler message 需逐项核实，不编造固定错误码 | 禁止收养高权限角色；执行前后零非申报差集 |
| install/verify 错前像或 callee 偷写数据 | 原件 RAISE 的 SQLSTATE/message（见各条原文；未显式指定 ERRCODE 的 RAISE EXCEPTION 为 P0001）；handler 无法证明只读必须拒绝，具体消息未核实 | 实际检查断言、绑定和调用闭包，不能只验 SHA |
| a102:s0008 / a108:s0001 / a114:s0018 交普通 control handler | 0A000 / Q60_CONTROL_DIRECTORY_SURGERY_REQUIRED:<id> | 未证明手术不得普通白名单直通 |
| a100:s0003 请求创建扩展 | 0A000 / Q60_CONTROL_EXTENSION_AUTHORITY_REQUIRED:uuid-ossp | 守住部署方创建权限；本组仅验前置 |
| 错触发器 OID、非 ALWAYS、额外触发器；函数 clone 多一权限或改配置 | 手术验收必须拒绝，当前具体 SQLSTATE/message 未核实，实施前固定契约 | 对照展开允许差集，阻止额外目录手术 |

14 个 install 候选须逐失败条件构造反例；13 个角色候选逐一检查全部属性，不能仅一例代表整组。a102 展开七张 P1 关系，a114 展开两张 Q68 关系 drop2/create8，a108 固定原标量函数派生源/目标、正文、owner/config/ACL；其余复杂 DO 逐条从完整 selector 提取所有分支、动态模板和写入集合，未完成前维持阻断。词法线索仅帮助定位，不替代该工作。

## 现有文件、pin 与重算边界

本次只新建本文，不修改上述输入或任何源码。后续可能涉及的原件已逐步列全；运行机制参考 utils/q60_unparsed_control.py、utils/audit_q60_unparsed_surgery.py、utils/q60_surgery_post_create.py、utils/audit_q60_implementation_conflicts.py、utils/q60_guard_upgrade.py、utils/q60_dependency_closure.py。它们仅是后续评估入口，本任务没有修改授权。原图、策略、生成器 pin、实现裁定、原资产、handler、selector、owner/ACL 或依赖边任一改变，均使依赖此输入的报告需要重算；必须新建 runtime-obligations-v4.json 及新版本关联报告，不得覆盖 runtime-obligations-v3.json 或已封存 v1–v6。固定 SQL/F0/ACL/原 writers 不改；o20_profile_schema、human_session 和 test_b0_preal_install_draft.py 不触及。CREATE SCHEMA 五步与 a068:s0031 首错不在本组授权范围。

分类计数：可先证明 27 / 需逐项证据 6 / 继续阻断 12。
