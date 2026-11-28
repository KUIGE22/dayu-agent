# Q60 策略增量规格：3 个 knowledge 函数字节段与 2 张表 DDL

日期：2026-11-27。任务：把 3 个 knowledge 函数的字节段和 2 张表的 DDL 排进 Q60 策略。
本文只记录已核实的事实和可机械执行的装配参数，不签发安装许可，不改 `installable` / `live_acl_verified`。

## 0. 结论

对象在现行策略中的状态已逐项核实（`creation-policy-v2.json`，6889 步、252 个 `source_pins`）：

| 对象 | 在 step `object` 中 | 在 `source_pins` 中 |
| --- | ---: | ---: |
| `guard_settlement_knowledge_exact_one_v1` | 0 | 0 |
| `guard_cost_resolution_knowledge_exact_one_v1` | 0 | 0 |
| `knowledge_cost_content_preimage_v1` | 0 | 0 |
| `dayu_o08_policy_source.seal_receipts_v1` | 0 | 0 |
| `dayu_shadow_execution.settlement_delegation_receipts_v1` | 0 | 0 |

按可装配性分三类：

| 类别 | 对象 | 状态 |
| --- | --- | --- |
| 新增独立资产，机械可装 | 2 个守卫函数 | 参数已全部算出，可直接落 step |
| 扩展已有资产切片 | `knowledge_cost_content_preimage_v1` | 参数已全部算出，可直接落 step |
| 被策略文本之外的事实阻断 | 2 张表 | 缺 schema 或 schema 步序倒置，须先解 |

`knowledge-functions.sql` 那份 settlement 守卫的函数体与 `SQL-performance-and-install-fix` 独立文件逐字节相同，与 `o15_deadline_commit_install.py` 所用的 `real-SQL-concentrated-fix` 版本不同。分叉已裁决，见 §2.2。

## 1. 已有先例：incident 守卫

策略里已经有一个"单函数独立资产"的完整先例，新增两步应严格照它的形状写。

`a011:s0001`（step 69）：

```json
{
  "id": "a011:s0001",
  "object": "function:dayu_platform.guard_incident_knowledge_exact_one_v1()",
  "object_type": "function",
  "requires": ["external:original-0010-real-I-and-M3-0009"],
  "source_reference": {
    "asset_bytes": 25811,
    "asset_sha256": "edba0563cef706798c3aa9ebf072e880c8873613868268cc0f7f2997ba32947d",
    "kind": "original_byte_selector",
    "selector": [0, 25810],
    "sha256": "a82563a131540b35aefabbd115de4c10b85680f14d58a09d3f47f8cf2a53ea4f",
    "source": "../full88-knowledge-SQL-performance-and-install-fix-20261024/guard_incident_knowledge_exact_one_v1.sql"
  }
}
```

配套 `source_byte_order` 键：

```json
"../full88-knowledge-SQL-performance-and-install-fix-20261024/guard_incident_knowledge_exact_one_v1.sql": {
  "basis": "strict original byte offsets and non-overlap, checked against the concrete topological sequence; no numeric-ID sorting",
  "ordered_steps": ["a011:s0001"],
  "source_order_sha256": "c098f8d0c9dac1eb8ed7c781dc3f143290cc4b9cc7fa69ec1b67fe126a65226c",
  "verified": true
}
```

**selector 规则（已用先例反证）**：单函数资产的 selector 是 `[0, bytes-1)`，去掉文件末尾的换行符。该文件 25811 字节，selector 上界 25810，且 `sha256(bytes[0:25810])` 正好等于 `a82563a1...`；取满 25811 字节则得到文件全量 sha `edba0563...`，不匹配。三个新资产沿用同一规则。

**已知缺陷（先例自身）**：`guard_incident_knowledge_exact_one_v1` 的独立文件只含 `CREATE FUNCTION`，不含 `ALTER ... OWNER` 和 `REVOKE`，而 `minimum-private-acl.sql`（`a010` 资产，13167 字节）对这三个守卫函数零命中。即先例 step 69 只装函数本体、未装 owner 与 ACL。新增两步如果照抄，会同样缺 owner/ACL。两种处理：一并登记各文件的 owner/revoke 动作，或先把这一类私有 ACL 缺口单独裁定。本文不擅自扩大为后者。

## 2. 三个 knowledge 函数

### 2.1 `guard_cost_resolution_knowledge_exact_one_v1` — 可装配

资产：`../full88-knowledge-SQL-performance-and-install-fix-20261024/guard_cost_resolution_knowledge_exact_one_v1.sql`

| 项 | 值 |
| --- | --- |
| 文件字节 | 31528 |
| `asset_sha256` | `2f5fb165d7417ea472092db770e1d6890c8e352e37933e3f5f707863a5bb05be` |
| `selector` | `[0, 31527]` |
| 切片 `sha256` | `a7fb95fed6cc3fed6eaded7dafa9b08c53496e3f94a2fa285ea5b5f6954a6177` |
| 文件内语句 | 仅 1 条 `CREATE FUNCTION`，无 ALTER/REVOKE |
| 函数体 `prosrc` sha | `4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1` |

**版本裁决依据**：`docs/plans/shadow-execution-owner-20261114/staged-o32-cost-guards.sql:29` 与 `:32` 对 `model_invocation_cost_resolutions.ct_cost_resolution_knowledge_exact_one` 和 `cost_resolution_knowledge_commits.ct_cost_resolution_knowledge_exact_one` 断言 `body_sha = 4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1`，只与本文选定的这份匹配。

**被排除的版本**：`../full88-knowledge-real-SQL-concentrated-fix-20261024/guard_cost_resolution_knowledge_exact_one_v1.sql`，31278 字节，文件 sha `c93cd728f0e7be18...`，`prosrc` sha `dc841bd8d7e8f206...`。其函数体多出 `v_prior_event_sha` / `v_prior_continuation` / `v_prior_enqueue` / `v_prior_economic` 四个变量，并把行相等判断改成 `ROW(...)` 复合比较。与 o32 断言不符，不得登记。

消费者：`a013:s0005`（step 160）、`a013:s0006`（step 167）。新 step 必须排在这两步之前。

### 2.2 `guard_settlement_knowledge_exact_one_v1` — 可装配，须记录分叉

资产：`../full88-knowledge-SQL-performance-and-install-fix-20261024/guard_settlement_knowledge_exact_one_v1.sql`

| 项 | 值 |
| --- | --- |
| 文件字节 | 30927 |
| `asset_sha256` | `968d1b29d51039abf9062d695dd1d9ae70079fcf135fe67b16b1de51fc53b7df` |
| `selector` | `[0, 30926]` |
| 切片 `sha256` | `f606060ab0d4af1fcd25466ad826b4eabc2c6391f8208e0d29b8e8146c98c8ae` |
| 文件内语句 | 仅 1 条 `CREATE FUNCTION`，无 ALTER/REVOKE |
| 函数体 `prosrc` sha | `4185eb8d8181bde5247a45695f2a0ebaa0a1ac8a8b6a74e73df3e0087853afeb` |

**分叉裁决**：同一函数名在两个归档目录下函数体不同，且没有任何断言文件锁过这两份的 `prosrc` sha。

| 版本 | 文件字节 | 文件 sha | `prosrc` sha | 采用 |
| --- | ---: | --- | --- | --- |
| `SQL-performance-and-install-fix` | 30927 | `968d1b29...` | `4185eb8d...` | **是** |
| `real-SQL-concentrated-fix` | 30572 | `c3e91b9a58f0d696b180adcbe2cd69ca3f503e209db2ff26564c489f222a83b6` | `a40bf3be...` | 否 |

裁决依据两条，互相独立且同时指向同一份：

1. `knowledge-functions.sql`（`a787dd...`，策略已 pin 的 178803 字节资产）中第 1043 行那份守卫，`prosrc` sha 实算为 `4185eb8d8181bde5247a45695f2a0ebaa0a1ac8a8b6a74e73df3e0087853afeb`，与本文选定的独立文件逐字节相同。
2. 策略对全部 knowledge 资产（含 `guard_incident_...sql`、`knowledge-functions.sql`、`knowledge-triggers.sql`）都取 `SQL-performance-and-install-fix` 目录；选 `real-SQL-conc` 会在同一函数族内引入第二个归档根。

**必须同时记录的后果**：`tests/integration/investment/o15_deadline_commit_install.py:65` 的 `_KNOWLEDGE_GUARD_PIN = c3e91b9a...` 装的是被排除的那份。该集成夹具描述的函数体与策略将要装的不同，两者不能同时声称为同一部署状态。要么该夹具随策略改 pin，要么把"O15 夹具装旧体"作为已知偏差登记。本文不单方面改测试。

**待补的决定**：`real-SQL-conc` 版本多出的 `ROW(...)` 复合行比较在语义上更强（把 `experiment_id`/`experiment_version`/`config_sha256`/`decision_batch_id` 等列一并纳入比较）。如果真实前沿上装的是这一份，则第 1 条依据只是"策略内部自洽"，不是"与真实部署一致"。这条只能用目标库实测 `pg_proc.prosrc` 关闭，静态推不出来。在实测前，本文的裁决是"策略内部一致"，不是"已确认与前沿一致"。

消费者：`a013:s0001`（step 150）、`a013:s0002`（step 154）。新 step 必须排在这两步之前。

### 2.3 `knowledge_cost_content_preimage_v1` — 扩展已有资产切片

没有独立资产文件，只能从策略已 pin 的 `knowledge-functions.sql` 取语句级切片。资产 `../full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql`，178803 字节，`asset_sha256 = a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171`。

现有安装切片是 `[74931, 80792)`（第 894–964 行），本函数位于第 501 行，在其之前。四条语句精确边界与切片 sha：

| 语句 | `[start, end)` | 字节数 | 切片 `sha256` |
| --- | --- | ---: | --- |
| `CREATE FUNCTION ... (p_row dayu_platform.model_invocation_cost_resolutions)` | `[38847, 39637)` | 790 | `91b706d6fef16b62d75e37117311d592d36240fcdefed734e7879d62f592465a` |
| `ALTER FUNCTION ... OWNER TO dayu_platform_function_owner` | `[39810, 39961)` | 151 | `b1ecf774e6eee0e14bf1ff447616003dcb732308cd1f8b57985979f1cde36828` |
| `REVOKE ALL PRIVILEGES ... FROM PUBLIC` | `[39963, 40107)` | 144 | `2c90cb33b5f66470329bd934a6207af6d950353d082ae14eafc32ac3534f8c29` |
| `REVOKE ALL PRIVILEGES ... FROM dayu_platform_app` | `[40109, 40264)` | 155 | `9db879cd2546922f8b647f0815ea93ff0bb71779b13a6554a89fa3bcc20801b1` |
| `REVOKE ALL PRIVILEGES ... FROM dayu_platform_audit`（第 5 条按同族补全待核） | `[40266, 40423)` | 157 | `7c3419303099095ebdb23a136d3024b619252c663c1f508ab36805bd52ab2f99` |

函数体 `prosrc` sha：`ba375250fd8a8e58f0540df9843304d88bdbeb1eaa4aff0407699236b716f812`。

区间互不重叠（已核），合计 1397 字节。

**此前的错误数字作废**：`external-prerequisite-reconciliation.md` 里记的字节偏移 `37465 / 85766 / 142760` 是错的，正确值是 `38847 / 89182 / 146808`。那份文档的行号（501 / 1043 / 1406）是对的，与字节偏移能对上同一批语句，所以结论不变，只是偏移要更正。

消费者：`a082:s0001`（step 3819）。四条切片都可以排在 `a012:s0116`（step 173）之前，因为 38847 < 74931，`source_byte_order` 的字节升序不破。

## 3. 两张表

### 3.1 文件内容

两份文件都不只建表。按"整文件都属于获批写集且无事务控制"的整块条件逐一核对过：两份都没有 `BEGIN` / `COMMIT` / `SAVEPOINT`。

`docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql`，11320 字节，sha `0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60`：

| 行 | 语句 |
| ---: | --- |
| 2 | `CREATE TABLE dayu_o08_policy_source.seal_receipts_v1` |
| 21–22 | `ENABLE ROW LEVEL SECURITY` / `FORCE ROW LEVEL SECURITY` |
| 23 | `CREATE POLICY staged_o08_seal_owner_v1` |
| 26–28 | `REVOKE ALL` + `GRANT SELECT,INSERT TO dayu_platform_function_owner` |
| 30–37 | `CREATE FUNCTION _staged_o08_seal_immutable_v1()` + `ALTER OWNER` + `REVOKE` |
| 39–44 | 两个 `CREATE TRIGGER` + 两条 `ENABLE ALWAYS TRIGGER` |
| 46–175 | `CREATE FUNCTION seal_staged_execution_policy_snapshot_v1(...)` + `ALTER` + `REVOKE` + `GRANT EXECUTE` |
| 177–178 | `GRANT SELECT,INSERT ON dayu_platform.quant_policy_snapshots` + `GRANT UPDATE (state,row_version,sealed_at)` |

`docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql`，12842 字节，sha `51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4`：

| 行 | 语句 |
| ---: | --- |
| 2 | `CREATE TABLE dayu_shadow_execution.settlement_delegation_receipts_v1` |
| 21–22 | `ENABLE` / `FORCE ROW LEVEL SECURITY` |
| 23 | `CREATE POLICY settlement_delegation_receipts_owner_v1` |
| 26–28 | `REVOKE ALL` + `GRANT SELECT,INSERT TO dayu_platform_function_owner` |
| 29–36 | 两个 `CREATE TRIGGER` + 两条 `ENABLE ALWAYS TRIGGER` |
| 38–179 | `CREATE FUNCTION delegate_settlement_continuation_v1(uuid,uuid,character)` + `ALTER` + `REVOKE` + `GRANT EXECUTE` |

### 3.2 阻断项

**阻断 1 — `dayu_o08_policy_source` schema 在策略中不存在。** 6889 步内 `schema:dayu_o08_policy_source` 零命中，`staged-o08-policy-seal.sql` 自身也不 `CREATE SCHEMA`。整文件块执行到第 2 行就报 `3F000`。必须先决定该 schema 由哪个资产创建，或该文件前补一条 schema 步。

**阻断 2 — `dayu_shadow_execution` schema 步序倒置。** schema 由 `a017:s0001` 创建，位于 step 6449；而 `settlement_delegation_receipts_v1` 的消费者 `a029:s0001` 在 step 3503。即使把表的 DDL 排在 3503 之前，也会因为 schema 还不存在而失败。这不是"加一个 step"能解的，需要重排 `a017:s0001` 与 `a029:s0001` 的相对顺序，会改动既有 6889 步的拓扑序，必须重算 `order_proof` 且需独立签发。

**阻断 3 — o08 文件跨越写到既有表。** 第 177–178 行对 `dayu_platform.quant_policy_snapshots` 做 `GRANT SELECT,INSERT` 和列级 `GRANT UPDATE`。按设计 §4.1，这属于"旧对象权限变化"，必须逐字段登记进允许转移 `U`，不能靠 schema 前缀通配允许。

**阻断 4 — 表与触发器分离。** 两个 `CONSTRAINT TRIGGER` 在 `a013:*` 已作为独立 step 存在（step 150/154/160/167），而表 DDL 文件内还含各自的一对 ALWAYS 触发器。整文件块执行会与既有触发器 step 重复创建同名触发器。要么拆块只取 `CREATE TABLE` 段，要么把既有触发器 step 划为 `baseline_provided`。

## 4. 顺带发现、不在本次范围的缺口

这三项会让"补了 3 个函数"仍不等于"knowledge 触发链可装"：

1. `knowledge-required-column-privileges.sql`（11985 字节，`SQL-performance-and-install-fix` 目录）不在策略 `source_pins` 内。守卫函数需要的 `GRANT UPDATE (knowledge_commit_ordinal)` / `GRANT UPDATE (event_ordinal)` 来自这里。
2. 两条 `RESTRICTIVE` 策略 `staged_deadline_knowledge_lock_only_v1`（表 `settlement_knowledge_commits`、`shadow_settlement_obligation_events`）在 6889 步内零命中。原始安装是"列级 GRANT + RESTRICTIVE 策略"成对出现的。
3. 三个守卫函数的 `ALTER OWNER` / `REVOKE` 无承载资产（见 §1）。

## 5. 插入位置与顺序证明

| 新 step | 必须早于 | 依据 |
| --- | --- | --- |
| settlement 守卫 | step 150 `a013:s0001`、step 154 `a013:s0002` | 触发器 `INSERT` 时按函数名解析 |
| cost resolution 守卫 | step 160 `a013:s0005`、step 167 `a013:s0006` | 同上 |
| content preimage 四条 | step 3819 `a082:s0001` | 函数体引用 |
| o08 表块 | step 4202 `a110:s0010` | 消费方引用 `seal_receipts_v1` |
| o15 表块 | step 3503 `a029:s0001` | 消费方 `%ROWTYPE` / `to_regclass` / `SELECT ... INTO STRICT` |

两个守卫的合理落点是紧跟先例 `a011:s0001`（step 69），即排在 150 之前且与同类资产相邻。content preimage 四条落在 `a012:s0116`（step 173）之前，保持 `source_byte_order` 字节升序。

需同步新增 `requires` 边（现行策略缺这几条，正是 `candidates: []` 的成因）：

- `a013:s0001` / `a013:s0002` → settlement 守卫 step
- `a013:s0005` / `a013:s0006` → cost resolution 守卫 step
- `a082:s0001` → content preimage 末条 step

新增边会改变 `requires` 图，`utils/check_q60_install_order.py` 的实际拓扑序校验必须重算，不能只改 step 不动 `order_proof`。

## 6. 交付载体

`creation-policy-v2.json` 是冻结产物，sha `8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174`，被四处硬 pin：

- `utils/audit_q60_pending_obligations.py:40`
- `utils/q60_f0_provided_objects.py:18`
- `tests/cli/workspace_migrations/test_q60_f0_provided_objects.py:186`
- `utils/check_q60_creation_policy.py:13`（`_PREVIOUS_SHA`）

所以不能原地改 v2。正确载体是照 v1→v2 的既有派生链再加一层：

- 新增 `utils/check_q60_creation_policy_v3.py`，`_PREVIOUS_SHA` 指向 v2 的 `8bedbe0d...`，`build_policy()` 在 v2 之上注入 §2 的 6 条新 step、2 个新 `source_pins`、2 条新 `source_byte_order`、以及 `knowledge-functions.sql` 的 `ordered_steps` 与 `source_order_sha256` 更新；
- 产出 `docs/plans/q60-formal-20261125/creation-policy-v3.json`；
- `validate_policy()` 沿用 `Q60_CREATION_POLICY_V2_DRIFT` 的严格逐字段 + 规范编码比对；
- 新单测覆盖：新资产摘要、selector 边界、切片 sha、插入位置、新增 `requires` 边、重复键拒绝。

两张表不进 v3 的 step 序列，直到 §3.2 的四个阻断各有结论。

## 7. 未决项

| 项 | 关闭方式 |
| --- | --- |
| settlement 守卫函数体是否与真实前沿一致 | 目标库实测 `pg_proc.prosrc` sha，静态推不出 |
| `dayu_o08_policy_source` schema 由谁创建 | 需裁定或补 schema 资产 |
| `a017:s0001`（schema，step 6449）与 `a029:s0001`（step 3503）步序倒置 | 需重算拓扑序并单独签发 |
| o08 文件对 `quant_policy_snapshots` 的权限变更 | 逐字段登记进允许转移 `U` |
| 表文件内 ALWAYS 触发器与既有 `a013:*` step 重复 | 拆块，或把既有 step 划为 `baseline_provided` |
| 三个守卫函数的 owner/ACL 承载资产 | 补 `knowledge-required-column-privileges.sql` 与 ALTER/REVOKE 动作 |

`installable`、`live_acl_verified` 保持 false。本文不启动 PG、不运行安装、不改既有 pins。
