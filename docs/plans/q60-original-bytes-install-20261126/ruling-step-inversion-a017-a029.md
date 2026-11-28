# Q60 步序倒置裁定：a017 / a029

## 1. 问题陈述

**先纠正任务书与仓库的差异。** `v3_injection.excluded` 的确写了 schema 在 6449、消费者在 3503，但这是继承的 **v2 零基索引**，不是 v3 一基执行序号。v2 一基位置分别为 6450、3504；v3 注入了 7 步后，实际分别为 **6457、3511**。两者相对倒置成立，但“a029 提前创建必定因缺 schema 失败”和“只能让 schema 提前”均不能直接由此推出。增量规格还写“6 条新 step”（`delta-knowledge-guards-and-tables.md` §6），实际 v3 是两守卫加五条 content 语句，共 7 条。以下一律以 v3 实际列表和原字节为准。

基线：6896 steps、254 source_pins；`after` 为 static_order_proven=6025、runtime_obligations_pending=770、unresolved=100、external_evidence_required=1；内部 requires 边为 13776。所有运行验证仍 not_run，installable/live_acl_verified=false。证据：`creation-policy-v3.json#/after`、`#/order_proof`、`#/v3_injection/excluded`（路径均相对 `docs/plans/q60-formal-20261125/`）。本文只作静态裁定，没有执行安装。

### 1.1 两步完整定义及原字节

#### a017:s0001：v3 第 6457 步

一手定义：`docs/plans/q60-formal-20261125/creation-policy-v3.json:6744`。selector 为半开区间；已只读核对整资产及切片 SHA-256 与 pin 一致。

```json
{
  "after_execution": [
    "immediate_step_post_check"
  ],
  "asset_order_resolution": {
    "basis": "validate_order_requires_graph_and_topological_sequence",
    "removed_static_issue": false,
    "requires_ref": "base#/steps/6449/requires",
    "runtime_validation_status": "not_run",
    "source_byte_order_is_proof": false
  },
  "base_step_ref": "base#/steps/6449",
  "baseline_status": "static_order_proven",
  "baseline_step_ref": "acl_proof#/effective_steps/6449",
  "before_execution": [
    "original_migration_lock",
    "single_root_transaction",
    "pinned_source_semantics",
    "exact_predecessors",
    "required_runtime_handlers",
    "completed_requires_before_each_step"
  ],
  "failure_policy_ref": "#/failure_policy",
  "id": "a017:s0001",
  "object": "schema:dayu_shadow_execution",
  "object_type": "schema",
  "original_base_issues": [],
  "original_issues": [],
  "previous_policy_ref": "previous_policy#/steps/6449",
  "previous_policy_status": "static_order_proven",
  "requires": [
    "a000:s1901",
    "external:original-0010-real-I-and-M3-0009"
  ],
  "requires_real_0010_I": true,
  "runtime_execution_authorized": false,
  "source_reference": {
    "asset_bytes": 5813,
    "asset_sha256": "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8",
    "kind": "original_byte_selector",
    "selector": [
      0,
      281
    ],
    "sha256": "7d339dffd16ed25430dcfe00031cccbe555b43fbd86e0017dbb54f8c6dc5af1f",
    "source": "../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql"
  },
  "static_basis": [
    {
      "category": "unchanged_acl_effective_status",
      "evidence": "acl_proof#/effective_steps/6449"
    }
  ],
  "static_unresolved": [],
  "status": "static_order_proven",
  "transferred_issues": [],
  "validation_status": "not_run"
}
```

配套 source_pins 记录：

```json
{
  "bytes": 5813,
  "path": "../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql",
  "sha256": "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8"
}
```

`source_byte_order` 的完整键是 `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql`，值为：

```json
{
  "basis": "strict original byte offsets and non-overlap, checked against the concrete topological sequence; no numeric-ID sorting",
  "ordered_steps": [
    "a017:s0001",
    "a017:s0002",
    "a017:s0003",
    "a017:s0004",
    "a017:s0005",
    "a017:s0006",
    "a017:s0007",
    "a017:s0008",
    "a017:s0009",
    "a017:s0010",
    "a017:s0011",
    "a017:s0012",
    "a017:s0013",
    "a017:s0014",
    "a017:s0015",
    "a017:s0016",
    "a017:s0017",
    "a017:s0018"
  ],
  "source_order_sha256": "868ff9559bd61fdb6df9636db3a238d7a529b9bd016e3275c12d9c0cbad76ee1",
  "verified": true
}
```

#### a029:s0001：v3 第 3511 步

一手定义：`docs/plans/q60-formal-20261125/creation-policy-v3.json:3798`。selector 为半开区间；已只读核对整资产及切片 SHA-256 与 pin 一致。

```json
{
  "after_execution": [
    "immediate_step_post_check",
    "exact_catalog_attributes",
    "oid_pair_identity",
    "exact_object_delta",
    "roles_targets_and_acl",
    "resolve_all_body_dependencies"
  ],
  "asset_order_resolution": {
    "basis": "validate_order_requires_graph_and_topological_sequence",
    "removed_static_issue": true,
    "requires_ref": "base#/steps/3503/requires",
    "runtime_validation_status": "not_run",
    "source_byte_order_is_proof": false
  },
  "base_step_ref": "base#/steps/3503",
  "baseline_status": "unresolved",
  "baseline_step_ref": "acl_proof#/effective_steps/3503",
  "before_execution": [
    "original_migration_lock",
    "single_root_transaction",
    "pinned_source_semantics",
    "exact_predecessors",
    "required_runtime_handlers",
    "exact_catalog_expectation",
    "catalog_before_image",
    "complete_body_dependency_contract",
    "completed_requires_before_each_step"
  ],
  "failure_policy_ref": "#/failure_policy",
  "id": "a029:s0001",
  "object": "function:dayu_platform._observe_brief_pending_checkpoint_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,pg_catalog.uuid)",
  "object_type": "function",
  "original_base_issues": [
    "asset_order",
    "body_dependencies",
    "catalog"
  ],
  "original_issues": [
    "asset_order",
    "body_dependencies",
    "catalog"
  ],
  "previous_policy_ref": "previous_policy#/steps/3503",
  "previous_policy_status": "unresolved",
  "requires": [
    "a015:p0055",
    "a015:p0078",
    "a015:p0080",
    "external:original-0010-real-I-and-M3-0009"
  ],
  "requires_real_0010_I": true,
  "runtime_execution_authorized": false,
  "source_reference": {
    "asset_bytes": 18354,
    "asset_sha256": "85752ca8fd198008311f0f42661f28ddbb05b0a4468de3109ad8f0eab5d6a485",
    "kind": "original_byte_selector",
    "selector": [
      0,
      17188
    ],
    "sha256": "e85a6214bf8545b7951e26a1726ba0e5f4f8056042190c2543ed62cb41233e46",
    "source": "docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql"
  },
  "static_basis": [
    {
      "category": "static_requires_graph_proven_runtime_execution_not_run",
      "evidence": "base#/steps/3503/requires",
      "issue": "asset_order"
    },
    {
      "category": "mandatory_runtime_obligation_not_validation",
      "evidence": "acl_proof#/effective_steps/3503/unresolved",
      "issue": "body_dependencies"
    },
    {
      "category": "mandatory_runtime_obligation_not_validation",
      "evidence": "acl_proof#/effective_steps/3503/unresolved",
      "issue": "catalog"
    }
  ],
  "static_unresolved": [],
  "status": "runtime_obligations_pending",
  "transferred_issues": [
    "body_dependencies",
    "catalog"
  ],
  "validation_status": "not_run"
}
```

配套 source_pins 记录：

```json
{
  "bytes": 18354,
  "path": "docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql",
  "sha256": "85752ca8fd198008311f0f42661f28ddbb05b0a4468de3109ad8f0eab5d6a485"
}
```

`source_byte_order` 的完整键是 `docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql`，值为：

```json
{
  "basis": "strict original byte offsets and non-overlap, checked against the concrete topological sequence; no numeric-ID sorting",
  "ordered_steps": [
    "a029:s0001",
    "a029:s0002",
    "a029:s0003",
    "a029:s0004",
    "a029:s0005",
    "a029:s0006",
    "a029:s0007"
  ],
  "source_order_sha256": "bd5c6d89e73c254774ca4c2038072e21840d2226afdc434ba70ae1e5026a2933",
  "verified": true
}
```

### 1.2 为什么 schema 落后：依赖边先决定可执行性，堆才裁决并列顺序

根因直接证据如下：

- `utils/check_q60_install_order.py:424-428` 记录 original395 尾步及 shadow_execution 文件阶段尾步；`:473-477` 对路径含 `/sql/shadow_execution/00` 的**每一步**附加阶段前驱。001 阶段前驱是 original395 的 `last395`，即 `a000:s1901`。不是只给建表语句加边；CREATE SCHEMA 与 REVOKE 都受到这一约束。
- `a017:s0001.requires` 明写 `a000:s1901`；后者在 v3 第6456步，源为 `../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql`，区间 `[3433924,3434322)`，切片 sha `b9ec81710e785a256a05fdaab33d8282e9216968934c45b06cf79d20cd355993`；该步是对 `_normal_settlement_append_event_v2_internal` 的 REVOKE。其资产 pin 为 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`，3434331 字节。
- `utils/check_q60_install_order.py:336-365` 的 Kahn 拓扑排序以 **step ID 字符串的小顶堆**选择已经就绪的节点；`:531-534` 调用它。文件路径/阶段前缀影响依赖的生成；字节偏移用于切片和同源证据；全局排序不按对象 namespace 或字节偏移，也不存在人工序号表。
- `utils/q60_creation_policy_baseline.py:194-208` 保持 install-order 与 ACL effective_steps 的列表身份；`utils/check_q60_creation_policy.py:86-107` 继承该列表；`utils/check_q60_creation_policy_v3.py:505-512` 仅按锚点插入7步、补边、验序。`:363-370` 是 v3 注入位置逻辑，不能误称为既有6889步的人工排序表。
- `utils/check_q60_install_order.py:440-445` 主要按**目标对象**所属 schema 和表引用补边，因此位于 `dayu_platform` 的 a029 函数体跨 schema 调用没有形成 a017 前驱；a028 多 schema GRANT 的现有 requires 也没有这条边。这解释了“现有图可以证明顺序”与“业务依赖完整”不是同一事实。

因此，在保留现有 requires 的前提下，只改变堆的排序优先级不可能把 a017 提到 a029 之前。若要前移，必须裁决并改写阶段依赖边；不能只移动 JSON 行而让 requires 指向后方。

### 1.3 a029 实际使用什么、哪里会失败

源文件 `docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql`：

- 第108行先以 `to_regclass('dayu_shadow_execution.settlement_delegation_receipts_v1') IS NOT NULL` 检查表；第109-110行是 `SELECT d.* INTO delegated FROM ...`，**不是 INTO STRICT**。第17行变量是 `delegated record`，不存在该委托表的 `%ROWTYPE` 声明；第10-19行的 `%ROWTYPE` 均指向 dayu_platform 的表。任务背景中把“%ROWTYPE / INTO STRICT”并列归给这张表不准确。
- 第153、204行调用 `dayu_shadow_execution._settled_observation_hash_v1`，第182行调用 `_lock_o15_buy_t1_knowledge_v1`。schema 存在不能替代这些函数的存在和 EXECUTE 权限。
- a029:s0001 是 `CREATE FUNCTION ... LANGUAGE plpgsql`。仅凭函数体中的限定名，不能断言其创建当场必报缺 schema；缺委托表时第108行保护可能直接跳过查询。若进入该分支且查询时表消失/权限不足，第109行可能失败；函数缺失时对应第153/182/204行是运行期失败点。确切首次失败、SQLSTATE、check_function_bodies 配置与分支路径**需实测**，本文不编造运行结果。
- a029:s0004/s0005 对应第222-227行触发器，直接绑定 `dayu_shadow_execution._immutable_request_v1()`，创建触发器前须有函数及权限。
- 更早的 **a028:s0002，v3第3510步**，在 `docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql:15`执行 `GRANT USAGE ON SCHEMA dayu_shadow_execution,dayu_platform TO dayu_published_brief_ack_owner`，是明确的 schema 直接消费；没有 schema 时该 GRANT 无法成功。不能把 a029 当成唯一或最早消费方。
- 若把新表提前加入，`staged-o15-settlement-delegation.sql:2` 的 `CREATE TABLE dayu_shadow_execution...` 也直接需要 schema。表体还需要 dayu_platform 的复合类型、外键父表（第11-19行）；整文件第29-34行还依赖 `_immutable_request_v1`。仅修 schema 顺序仍不等于该文件整体可安装。

### 1.4 其他依赖与全量静态清单

只读扫描6896步各自实际 selector 字节，455步含 `dayu_shadow_execution`（包括 a017:s0001），其中301步有显式 `requires: a017:s0001`；这301步均在 schema 之后。schema 之前有65步出现该名称，包含 a029:s0001，故**其他早期候选64步**。它们分属函数体、触发器、GRANT、DO/未解析块等；字节出现是保守待审集合，字符串/动态 SQL 不冒充已证明的立即绑定依赖。清单也覆盖 search_path 引用，不能漏掉它们。

下表逐一列出 step id 与 v3 一基序号。标记“早”表示在6457之前，需连带纳入依赖补齐/后移审查；“边”表示现已有 a017:s0001 直接边。无标记者仍应核对具体函数/表的供给边。路径是 source_byte_order 键；一手来源为 v3 对应 step id 的 source_reference.selector（同时核对 source pin 与切片摘要，全部一致），并非按全文件搜索把未安装字节算进来。

| 原字节源 / source_byte_order 键 | step id / v3序号 |
| --- | --- |
| `docs/plans/shadow-execution-owner-20261114/bounded-brief-human-ack.sql` | `a028:s0002` / 3510（早）；`a028:s0003` / 6719；`a028:s0004` / 6720（边）；`a028:s0006` / 6722；`a028:s0007` / 6723（边）；`a028:s0008` / 6724（边）；`a028:s0009` / 6725（边）；`a028:s0010` / 6726（边）；`a028:s0011` / 6727；`a028:s0012` / 6728；`a028:s0013` / 6729（边）；`a028:s0014` / 6730（边）；`a028:s0015` / 6731；`a028:s0016` / 6732（边）；`a028:s0017` / 6733（边）；`a028:s0018` / 6734（边）；`a028:s0019` / 6735（边）；`a028:s0020` / 6736（边）；`a028:s0021` / 6737（边）；`a028:s0022` / 6738（边）；`a028:s0023` / 6739（边）；`a028:s0024` / 6740；`a028:s0025` / 6741 |
| `docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql` | `a029:s0001` / 3511（早）；`a029:s0004` / 3514（早）；`a029:s0005` / 3515（早） |
| `docs/plans/shadow-execution-owner-20261114/brief-settlement-knowledge-cut.sql` | `a030:s0002` / 3519（早） |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-owner-checkpoint.sql` | `a042:s0001` / 3529（早）；`a042:s0002` / 6554（边）；`a042:s0003` / 6555 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-owner-plan.sql` | `a043:s0001` / 3530（早） |
| `docs/plans/shadow-execution-owner-20261114/calibration-confidence-policy.sql` | `a066:s0018` / 3575（早）；`a066:s0019` / 3576（早） |
| `docs/plans/shadow-execution-owner-20261114/calibration-interval-policy.sql` | `a067:s0018` / 3597（早）；`a067:s0019` / 3598（早） |
| `docs/plans/shadow-execution-owner-20261114/common-forward-return-missing.sql` | `a068:s0007` / 3608（早）；`a068:s0008` / 3609（早）；`a068:s0027` / 3628（早）；`a068:s0028` / 3629（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-cash-valuation.sql` | `a070:s0005` / 3642（早）；`a070:s0006` / 3643（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-coverage.sql` | `a072:s0015` / 3670（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-cut.sql` | `a073:s0024` / 3694（早）；`a073:s0025` / 3695（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-final.sql` | `a075:s0005` / 3708（早）；`a075:s0031` / 3734（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-held-valuation.sql` | `a076:s0001` / 3735（早）；`a076:s0010` / 3744（早）；`a076:s0011` / 3745（早）；`a076:s0014` / 3748（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-calendar-grid.sql` | `a069:s0008` / 3762（早）；`a069:s0009` / 3763（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-mark-grid.sql` | `a077:s0012` / 3783（早）；`a077:s0013` / 3784（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-pairs.sql` | `a078:s0001` / 3796（早） |
| `docs/plans/shadow-execution-owner-20261114/common-outcome-reject-avoided-loss.sql` | `a080:s0001` / 3811（早） |
| `docs/plans/shadow-execution-owner-20261114/human-brief-continuation-items.sql` | `a084:s0001` / 3834（早） |
| `docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql` | `a083:s0016` / 3866（早）；`a083:s0017` / 3867（早）；`a083:s0033` / 3883（早）；`a083:s0034` / 3884（早） |
| `docs/plans/shadow-execution-owner-20261114/human-brief-eligible-pause.sql` | `a086:s0027` / 3913（早）；`a086:s0028` / 3914（早） |
| `docs/plans/shadow-execution-owner-20261114/human-brief-external-gate.sql` | `a087:s0015` / 3929（早）；`a087:s0016` / 3930（早） |
| `docs/plans/shadow-execution-owner-20261114/human-brief-threshold-pause.sql` | `a097:s0025` / 4063（早）；`a097:s0026` / 4064（早） |
| `docs/plans/shadow-execution-owner-20261114/ineligible-checkpoints.sql` | `a100:s0012` / 4084（早）；`a100:s0013` / 4085（早） |
| `docs/plans/shadow-execution-owner-20261114/ineligible-proposal-finalization.sql` | `a101:s0025` / 4112（早）；`a101:s0026` / 4113（早） |
| `docs/plans/shadow-execution-owner-20261114/ineligible-treatment-lines.sql` | `a102:s0008` / 4128（早）；`a102:s0011` / 4131（早）；`a102:s0012` / 4132（早） |
| `docs/plans/shadow-execution-owner-20261114/ineligible-unit-transitions.sql` | `a103:s0011` / 4145（早） |
| `docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql` | `a110:s0016` / 4216（早）；`a110:s0017` / 4217（早） |
| `docs/plans/shadow-execution-owner-20261114/p09-history-capacity.sql` | `a112:s0014` / 4248（早）；`a112:s0015` / 4249（早） |
| `docs/plans/shadow-execution-owner-20261114/p09-human-brief-incident-pause.sql` | `a113:s0025` / 4284（早）；`a113:s0026` / 4285（早） |
| `docs/plans/shadow-execution-owner-20261114/portfolio-outcome-held.sql` | `a118:s0001` / 4323（早） |
| `docs/plans/shadow-execution-owner-20261114/published-brief-read.sql` | `a120:s0002` / 4336（早）；`a120:s0003` / 4337（早）；`a120:s0008` / 6760（边）；`a120:s0009` / 6761（边）；`a120:s0010` / 6762；`a120:s0011` / 6763 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-publisher.sql` | `a123:s0003` / 4362（早）；`a123:s0009` / 6810（边）；`a123:s0010` / 6811（边）；`a123:s0011` / 6812（边）；`a123:s0012` / 6813（边）；`a123:s0013` / 6814（边）；`a123:s0014` / 6815（边）；`a123:s0015` / 6816（边）；`a123:s0016` / 6817（边）；`a123:s0017` / 6818（边）；`a123:s0018` / 6819（边）；`a123:s0019` / 6820（边）；`a123:s0020` / 6821（边）；`a123:s0021` / 6822（边）；`a123:s0022` / 6823（边）；`a123:s0023` / 6824（边）；`a123:s0024` / 6825（边）；`a123:s0025` / 6826；`a123:s0026` / 6827；`a123:s0027` / 6828；`a123:s0029` / 6830；`a123:s0031` / 6832 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-request-hooks.sql` | `a125:s0001` / 4389（早） |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-intent.sql` | `a127:s0003` / 4392（早）；`a127:s0009` / 6836（边）；`a127:s0010` / 6837（边）；`a127:s0011` / 6838（边）；`a127:s0012` / 6839（边）；`a127:s0013` / 6840（边）；`a127:s0014` / 6841（边）；`a127:s0015` / 6842（边）；`a127:s0016` / 6843（边）；`a127:s0017` / 6844（边）；`a127:s0018` / 6845（边）；`a127:s0019` / 6846（边）；`a127:s0020` / 6847（边）；`a127:s0021` / 6848；`a127:s0022` / 6849；`a127:s0023` / 6850 |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-confirmation.sql` | `a134:s0008` / 4452（早） |
| `docs/plans/shadow-execution-owner-20261114/unit-outcome-ineligible.sql` | `a140:s0001` / 4475（早） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/001_schema.sql` | `a017:s0001` / 6457；`a017:s0002` / 6458（边）；`a017:s0003` / 6459（边）；`a017:s0004` / 6460（边）；`a017:s0005` / 6461（边）；`a017:s0006` / 6462（边）；`a017:s0007` / 6463（边）；`a017:s0008` / 6464（边）；`a017:s0009` / 6465（边）；`a017:s0010` / 6466（边）；`a017:s0011` / 6467（边）；`a017:s0012` / 6468（边）；`a017:s0013` / 6469（边）；`a017:s0014` / 6470（边）；`a017:s0015` / 6471；`a017:s0016` / 6472（边）；`a017:s0017` / 6473（边）；`a017:s0018` / 6474（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/002_codecs.sql` | `a018:s0001` / 6475（边）；`a018:s0002` / 6476（边）；`a018:s0003` / 6477（边）；`a018:s0004` / 6478（边）；`a018:s0005` / 6479（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/003_auth.sql` | `a019:s0001` / 6480（边）；`a019:s0002` / 6481（边）；`a019:s0003` / 6482（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/004_requests.sql` | `a020:s0001` / 6483（边）；`a020:s0002` / 6484（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/005_execution.sql` | `a021:s0001` / 6485（边）；`a021:s0002` / 6486（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/006_finalizer.sql` | `a022:s0001` / 6487（边） |
| `../full88-next-business-owner-existing22-corrective-runtime-v6-20261026/dayu/investment/storage/sql/shadow_execution/007_grants.sql` | `a023:s0017` / 6490（边）；`a023:s0018` / 6491（边）；`a023:s0019` / 6492（边）；`a023:s0020` / 6493（边）；`a023:s0021` / 6494（边）；`a023:s0022` / 6495（边）；`a023:s0023` / 6496（边）；`a023:s0024` / 6497（边）；`a023:s0025` / 6498（边）；`a023:s0026` / 6499（边）；`a023:s0027` / 6500（边）；`a023:s0028` / 6501（边）；`a023:s0029` / 6502（边）；`a023:s0030` / 6503（边）；`a023:s0031` / 6504；`a023:s0032` / 6505；`a023:s0033` / 6506；`a023:s0034` / 6507；`a023:s0035` / 6508 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-checkpoint-before.sql` | `a032:s0001` / 6509（边）；`a032:s0002` / 6510（边）；`a032:s0003` / 6511 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-checkpoint-proposal-ready.sql` | `a033:s0001` / 6512（边）；`a033:s0002` / 6513（边）；`a033:s0003` / 6514 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-child-manifest.sql` | `a034:s0001` / 6515（边）；`a034:s0002` / 6516（边）；`a034:s0003` / 6517 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-deployment-pin.sql` | `a035:s0001` / 6518（边）；`a035:s0002` / 6519（边）；`a035:s0003` / 6520（边）；`a035:s0004` / 6521（边）；`a035:s0005` / 6522（边）；`a035:s0006` / 6523（边）；`a035:s0007` / 6524；`a035:s0008` / 6525 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-effect-carrier.sql` | `a036:s0001` / 6526（边）；`a036:s0002` / 6527（边）；`a036:s0003` / 6528（边）；`a036:s0004` / 6529（边）；`a036:s0005` / 6530（边）；`a036:s0006` / 6531（边）；`a036:s0007` / 6532 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-fill-combined.sql` | `a037:s0001` / 6533（边）；`a037:s0002` / 6534（边）；`a037:s0003` / 6535 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-intent.sql` | `a038:s0001` / 6536（边）；`a038:s0002` / 6537（边）；`a038:s0003` / 6538 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-ledger-plan.sql` | `a039:s0001` / 6539（边）；`a039:s0002` / 6540（边）；`a039:s0003` / 6541 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-locked-capture.sql` | `a040:s0001` / 6542（边）；`a040:s0002` / 6543（边）；`a040:s0003` / 6544 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-order.sql` | `a041:s0003` / 6545（边）；`a041:s0004` / 6546（边）；`a041:s0005` / 6547（边）；`a041:s0006` / 6548（边）；`a041:s0007` / 6549（边）；`a041:s0008` / 6550（边）；`a041:s0009` / 6551（边）；`a041:s0010` / 6552（边）；`a041:s0011` / 6553 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-pre-e.sql` | `a044:s0003` / 6556（边）；`a044:s0004` / 6557（边）；`a044:s0005` / 6558（边）；`a044:s0006` / 6559（边）；`a044:s0007` / 6560 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-replay.sql` | `a045:s0001` / 6561（边）；`a045:s0002` / 6562（边）；`a045:s0003` / 6563（边）；`a045:s0004` / 6564（边）；`a045:s0005` / 6565（边）；`a045:s0006` / 6566；`a045:s0007` / 6567；`a045:s0008` / 6568（边）；`a045:s0009` / 6569（边）；`a045:s0010` / 6570（边）；`a045:s0011` / 6571（边）；`a045:s0012` / 6572（边）；`a045:s0013` / 6573（边）；`a045:s0014` / 6574（边）；`a045:s0015` / 6575（边）；`a045:s0016` / 6576（边）；`a045:s0017` / 6577（边）；`a045:s0018` / 6578 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-reservation-hashes.sql` | `a046:s0001` / 6579（边）；`a046:s0002` / 6580（边）；`a046:s0003` / 6581 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-reservation-rows.sql` | `a047:s0001` / 6582（边）；`a047:s0002` / 6583（边）；`a047:s0003` / 6584（边）；`a047:s0004` / 6585（边）；`a047:s0005` / 6586（边）；`a047:s0006` / 6587（边）；`a047:s0007` / 6588（边）；`a047:s0008` / 6589（边）；`a047:s0009` / 6590（边）；`a047:s0010` / 6591（边）；`a047:s0011` / 6592（边）；`a047:s0012` / 6593（边）；`a047:s0013` / 6594（边）；`a047:s0014` / 6595（边）；`a047:s0015` / 6596（边）；`a047:s0016` / 6597（边）；`a047:s0017` / 6598 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-reserve-plan.sql` | `a048:s0001` / 6599（边）；`a048:s0002` / 6600（边）；`a048:s0003` / 6601 |
| `docs/plans/shadow-execution-owner-20261114/buy-admission-write.sql` | `a049:s0006` / 6602（边）；`a049:s0007` / 6603（边）；`a049:s0008` / 6604（边）；`a049:s0009` / 6605（边）；`a049:s0010` / 6606（边）；`a049:s0011` / 6607（边）；`a049:s0012` / 6608 |
| `docs/plans/shadow-execution-owner-20261114/buy-checkpoint-treatment.sql` | `a050:s0003` / 6609（边）；`a050:s0004` / 6610（边）；`a050:s0005` / 6611；`a050:s0006` / 6612（边）；`a050:s0007` / 6613（边）；`a050:s0008` / 6614 |
| `docs/plans/shadow-execution-owner-20261114/buy-claim-economic-inputs.sql` | `a051:s0002` / 6615（边）；`a051:s0003` / 6616（边）；`a051:s0004` / 6617 |
| `docs/plans/shadow-execution-owner-20261114/buy-combined-deployment-pin.sql` | `a052:s0001` / 6618（边）；`a052:s0002` / 6619（边）；`a052:s0003` / 6620；`a052:s0004` / 6621（边）；`a052:s0005` / 6622（边）；`a052:s0006` / 6623（边）；`a052:s0007` / 6624（边）；`a052:s0008` / 6625（边）；`a052:s0009` / 6626（边）；`a052:s0010` / 6627；`a052:s0011` / 6628 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-child-manifest.sql` | `a053:s0001` / 6629（边）；`a053:s0002` / 6630（边）；`a053:s0003` / 6631 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-economic-source.sql` | `a054:s0001` / 6632（边）；`a054:s0002` / 6633（边）；`a054:s0003` / 6634（边）；`a054:s0004` / 6635（边）；`a054:s0005` / 6636 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-ledger-plan.sql` | `a055:s0001` / 6637（边）；`a055:s0002` / 6638（边）；`a055:s0003` / 6639（边）；`a055:s0004` / 6640（边）；`a055:s0005` / 6641 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-native-leaves.sql` | `a056:s0001` / 6642（边）；`a056:s0002` / 6643（边）；`a056:s0003` / 6644（边）；`a056:s0004` / 6645（边）；`a056:s0005` / 6646 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-native-transitions.sql` | `a057:s0003` / 6647（边）；`a057:s0004` / 6648（边）；`a057:s0005` / 6649（边）；`a057:s0006` / 6650（边）；`a057:s0007` / 6651（边）；`a057:s0008` / 6652（边）；`a057:s0009` / 6653（边）；`a057:s0010` / 6654（边）；`a057:s0011` / 6655（边）；`a057:s0012` / 6656（边）；`a057:s0013` / 6657（边）；`a057:s0014` / 6658（边）；`a057:s0015` / 6659（边）；`a057:s0016` / 6660（边）；`a057:s0017` / 6661 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-pre-e.sql` | `a058:s0001` / 6662（边）；`a058:s0002` / 6663（边）；`a058:s0003` / 6664 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-state-roots.sql` | `a059:s0001` / 6665（边）；`a059:s0002` / 6666（边）；`a059:s0003` / 6667（边）；`a059:s0004` / 6668（边）；`a059:s0005` / 6669（边）；`a059:s0006` / 6670（边）；`a059:s0007` / 6671（边）；`a059:s0008` / 6672（边）；`a059:s0009` / 6673（边）；`a059:s0010` / 6674（边）；`a059:s0011` / 6675（边）；`a059:s0012` / 6676（边）；`a059:s0013` / 6677 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-t1-detached.sql` | `a060:s0001` / 6678（边）；`a060:s0002` / 6679（边）；`a060:s0003` / 6680（边）；`a060:s0004` / 6681（边）；`a060:s0005` / 6682 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-t1-plan.sql` | `a061:s0003` / 6683（边）；`a061:s0004` / 6684（边）；`a061:s0005` / 6685（边）；`a061:s0006` / 6686（边）；`a061:s0007` / 6687（边）；`a061:s0008` / 6688（边）；`a061:s0009` / 6689（边）；`a061:s0010` / 6690（边）；`a061:s0011` / 6691 |
| `docs/plans/shadow-execution-owner-20261114/buy-fill-write.sql` | `a062:s0006` / 6692（边）；`a062:s0007` / 6693（边）；`a062:s0008` / 6694（边）；`a062:s0009` / 6695（边）；`a062:s0010` / 6696（边）；`a062:s0011` / 6697；`a062:s0012` / 6698；`a062:s0013` / 6699（边）；`a062:s0014` / 6700（边）；`a062:s0015` / 6701（边）；`a062:s0016` / 6702（边）；`a062:s0017` / 6703（边）；`a062:s0018` / 6704（边）；`a062:s0019` / 6705（边）；`a062:s0020` / 6706（边）；`a062:s0021` / 6707 |
| `docs/plans/shadow-execution-owner-20261114/buy-market-reference.sql` | `a063:s0007` / 6708（边）；`a063:s0008` / 6709（边）；`a063:s0009` / 6710 |
| `docs/plans/shadow-execution-owner-20261114/buy-opening-funding-preflight.sql` | `a064:s0001` / 6711（边）；`a064:s0002` / 6712（边）；`a064:s0003` / 6713 |
| `docs/plans/shadow-execution-owner-20261114/buy-source-population.sql` | `a065:s0005` / 6714（边）；`a065:s0006` / 6715（边）；`a065:s0007` / 6716 |
| `docs/plans/shadow-execution-owner-20261114/human-review-action.sql` | `a099:s0001` / 6717（边）；`a099:s0002` / 6718（边）；`a099:s0003` / 6742（边）；`a099:s0004` / 6743（边）；`a099:s0005` / 6744（边）；`a099:s0006` / 6745（边）；`a099:s0007` / 6746；`a099:s0008` / 6747；`a099:s0010` / 6749（边）；`a099:s0011` / 6750（边）；`a099:s0012` / 6751（边）；`a099:s0013` / 6752；`a099:s0014` / 6753 |
| `docs/plans/shadow-execution-owner-20261114/post-lock-buy-preflight.sql` | `a119:s0001` / 6754（边）；`a119:s0002` / 6755（边）；`a119:s0003` / 6756（边）；`a119:s0004` / 6757（边）；`a119:s0005` / 6758；`a119:s0006` / 6759（边） |
| `docs/plans/shadow-execution-owner-20261114/shadow-execution-late-claim.sql` | `a121:s0001` / 6764（边）；`a121:s0002` / 6765（边）；`a121:s0003` / 6766（边）；`a121:s0004` / 6767（边）；`a121:s0005` / 6768；`a121:s0006` / 6769 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-binding.sql` | `a122:s0007` / 6770；`a122:s0020` / 6783；`a122:s0029` / 6792；`a122:s0030` / 6793；`a122:s0031` / 6794；`a122:s0032` / 6795；`a122:s0033` / 6796；`a122:s0034` / 6797；`a122:s0035` / 6798；`a122:s0045` / 6808（边）；`a122:s0046` / 6809（边） |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-config-source.sql` | `a126:s0001` / 6833（边）；`a126:s0002` / 6834（边）；`a126:s0003` / 6835 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-market-source.sql` | `a128:s0003` / 6852（边）；`a128:s0004` / 6853（边）；`a128:s0005` / 6854 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-source-approvals.sql` | `a129:s0012` / 6855（边）；`a129:s0013` / 6856（边）；`a129:s0014` / 6857 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-source-selection.sql` | `a130:s0001` / 6858（边）；`a130:s0002` / 6859（边）；`a130:s0003` / 6860（边）；`a130:s0004` / 6861（边）；`a130:s0005` / 6862（边）；`a130:s0006` / 6863（边）；`a130:s0007` / 6864 |
| `docs/plans/shadow-execution-owner-20261114/shadow-fill-tradability-source.sql` | `a131:s0001` / 6865（边）；`a131:s0002` / 6866（边）；`a131:s0003` / 6867（边）；`a131:s0004` / 6868（边）；`a131:s0005` / 6869（边）；`a131:s0006` / 6870（边）；`a131:s0007` / 6871 |
| `docs/plans/shadow-execution-owner-20261114/staged-o14-buy-t1-parent.sql` | `a133:s0001` / 6872（边）；`a133:s0002` / 6873（边）；`a133:s0003` / 6874（边）；`a133:s0004` / 6875（边）；`a133:s0005` / 6876；`a133:s0006` / 6877 |
| `docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql` | `a135:s0001` / 6878（边）；`a135:s0002` / 6879（边）；`a135:s0003` / 6880（边）；`a135:s0004` / 6881（边）；`a135:s0005` / 6882 |

301条既有 schema 边不需因后移方案而重定向；65条早期候选需要连带约束。即便 schema 顺序修好，上表中的具体表/函数、DO派生、权限和完整 body_dependencies 仍须分别关闭，不能一律改成 static_order_proven。

## 2. 可选方案

### (a) 修改排序规则，让 a017 前移

严格“只改排序优先级、不改 requires”不可行：a017必须等待 a000:s1901。可实施的变体是把 schema bootstrap 与001其余阶段分开裁决：让 a017:s0001、a017:s0002（PUBLIC REVOKE）不再等待 a000:s1901，改为依赖已证明存在的授权角色和真实外部前沿，保持两步原字节和先后关系。其余001步骤继续受原阶段约束。再为65条早期候选逐条补 `requires: a017:s0002`，使 schema 与私有权限初始化先完成。这需改67条既有步骤定义（2条解除/替换阶段前驱，65条补边），移动两条 bootstrap 步；没有新增 step，不改两份 SQL pin、不改其他 source_pins。

两个原 source_byte_order 键及 ordered_steps/selector/hash 不变；a017两步仍在同源最前，字节序摘要可保持，verified须重新核验。全局 order_proof、反向引用索引和派生策略须重算。这里明确承认改变了原阶段语义，不把它包装成无语义的排序修复。

### (b) 策略插入前置 schema 创建步，保留原两步不动

可从已 pin 的 a017原资产复用 `[0,281)` 新建 bootstrap step，并复用 `[281,337)` 增加前置 REVOKE，锚定在a028:s0002之前；对另外64条早期候选补边，a029:s0001按题设保持原requires及原字节。复用资产不新增source pin，但要登记新的 selector 与来源关系。

**原样重复执行不可行**：新步已经 CREATE SCHEMA，原 a017:s0001 再执行同一条无 IF NOT EXISTS 的 CREATE 会重复对象失败。且同源相同 selector 重叠，触发 `utils/check_q60_acl_resolution.py:288-301` 的非重叠要求。只加CREATE一个step为6897步；连PUBLIC REVOKE一起加为6898步，但二者均不能作为合格执行策略。改成 IF NOT EXISTS 会改原语义/新SQL资产；把旧创建步标作 baseline_provided、alias或skip则违反“原两步不动”的条件，并需新执行/验真契约。不得把这些改动隐藏在排序里。

### (c) 若有人工排序表，则修改人工表

经上述生成链核实，没有独立人工排序表。v3的锚点表只控制7条新增knowledge步骤；改它无法解除a017→a000:s1901。仅手改steps列表也不能通过依赖验序与严格派生比较。此方案条件不成立；不实施时0条步骤、0 pins变化，6896/254及6025/770不变；强行实施则策略无效，不能给出合格的新计数。

### (d) 保留原阶段边，补依赖后把早期消费步骤后移

在新的派生策略层，对§1.4列出的65条“早”步骤逐条增加 `requires: a017:s0002`，保留所有既有边和SQL字节；以v3原列表索引作为就绪节点的稳定优先级，重新做拓扑排序。不新增步骤，不移除/覆盖原schema创建，不解除001等待original395完成的约束。schema bootstrap完成后再执行这些消费方，是更保守的修复方向。

本方案使用65条保守约束，尚不声称这些全部是立即绑定依赖。实施审查须逐条解释其意图；不能由本文的字节命中自动升级为已验真的业务依赖。a029需要的新委托表另立DDL纳入裁定；此处不偷偷新增表step或移除excluded。

## 3. 影响面

| 方案 | 既有step定义改动 | 新step | 原SQL source pins改动 / 新pin | steps / pins | static_order_proven / runtime_obligations_pending |
| --- | ---: | ---: | --- | --- | --- |
| (a) 单改排序优先级 | 0 | 0 | 0 / 0 | 6896 / 254，不能解阻 | 6025 / 770，不能视为新证明 |
| (a) bootstrap分拆变体 | 67 | 0 | 0 / 0 | 6896 / 254 | 若只改边与顺序、保留状态则6025 / 770；新阶段许可需独立证据 |
| (b) 原样新增CREATE | 64条补边，原a017/a029定义不变 | 1（含REVOKE为2） | 0 / 0（复用原资产） | 6897 / 254（或6898 / 254），无效 | 若新步按schema/DCL分类为static，则6026 / 770（两步6027 / 770）；仅是失败候选的账面数，非可接受结果 |
| (c) 人工表 | 不存在 | 0 | 0 / 0 | 6896 / 254 | 6025 / 770，不实施 |
| (d) 补边后移 | 65 | 0 | 0 / 0 | 6896 / 254 | 6025 / 770，原未决状态全部保留 |

(d)仅以已读JSON作内存静态演算：增加65条边后内部边数13841，稳定Kahn排序能输出全部6896节点，无环；2949条既有步骤的一基位置变化（含原3510至6458这一闭区间）。a017:s0001/s0002变为第6137/6138步，a028:s0002/a029:s0001变为第6139/6140步。**65是定义改动数，2949是位置变动数**；不能混写成只动两步。该演算不写JSON、不导入/运行安装器，也不是仓库门禁或PG验收。对所有 source_byte_order.ordered_steps 校验新相对位置，未出现倒序；列表成员、selector、摘要材料未改，source_order_sha256无需改值，verified及全图证明仍须正式重算。

任何有效的(a)/(b)/(d)都改变steps、requires或order_proof，若直接覆盖现v3，必与 `utils/check_q60_creation_policy_v3.py:567-580` 的逐字段与规范字节重建比较不符，触发 `Q60_CREATION_POLICY_V3_DRIFT`。应保持v2/v3冻结，另建以v3为前层的派生策略与检查器；本任务仅写本裁定，不实施。新的previous_policy摘要/派生层元数据不是SQL source pin变化；`authority_source_pins`也不应借此改动。

(d)新增65条边后，现有正文里的索引证据要区分“冻结基线引用”与“新列表引用”，不得把旧 previous_policy_ref/base_step_ref 数字当作新序号机械改写。order_proof不能仅改边数；需要正式图校验、同源非重叠校验、来源及完整依赖审查。无论方案如何，仍有100 unresolved、1 external_evidence_required，不能把排序修复称为可安装。

## 4. 推荐项与不推荐理由

**推荐(d)：保留原阶段前驱，给65条早期候选补schema与PUBLIC REVOKE完成依赖，再稳定拓扑后移，作为单独签发的派生策略。** 它修改65条既有step定义、2949条步骤位置，SQL source pin改动0、新增pin0；总数保持6896步/254 pins，6025/770状态计数不变。此推荐仅关闭schema顺序层问题，不签发表装配或完整body依赖。

不选(a)单改排序：无法跨越真实requires；不优先选(a)分拆变体：需要解除已经承诺的original395→001阶段约束，必须额外证明bootstrap可独立执行，权限窗口与阶段边界风险高于保留原边后移。不选(b)：重复CREATE、同源selector重叠均是直接结构冲突，“原两步不动”与成功执行不相容。不选(c)：仓库不存在可改的人工表。

“必须schema前移”被高估；需要满足的是生产者先于消费者。既有schema阶段有强前驱时，后移消费者更符合现有约束。若后续实测证明业务必须更早提供schema，可再凭证据选择(a)分拆变体，不能提前删除阶段边。

## 5. 所需新证据

- 授权实施者：确认65条保守边的逐条语义，以及新派生策略的边集合、稳定优先级、顺序摘要、同源顺序与原前沿约束；重新签发order_proof，不能以本报告内存演算代替正式检查器。
- 目标库实测：`dayu_shadow_execution` 的pg_namespace OID、nspowner、nspacl原始值、effective ACL；`dayu_platform_function_owner` 的pg_roles目录行、迁移执行者能否以该角色创建schema；前置不存在与同名漂移均须按契约拒绝。本文无任何实测值。
- a028 schema GRANT 与a029触发器/函数：绑定目标OID、owner、raw/effective ACL、角色可达性、pg_proc/prolang/prosrc/proconfig、pg_trigger目录行和首次失败语句/SQLSTATE。确认 check_function_bodies 与受保护/非受保护分支的实际行为，不能推测CREATE FUNCTION必报错。
- 新委托表另需证据：完整DDL的原文件pin、切片、FK父表/复合类型与 `_immutable_request_v1` 供给边；pg_class/pg_attribute/pg_constraint/pg_policy/pg_trigger、RLS/FORCE、表owner与raw/effective ACL。确认新增表DDL不会引入重复触发器/跨对象未授权写集，再决定如何解除v3 excluded。
- 真实外部 `external:original-0010-real-I-and-M3-0009`、同根completed前驱、正反例与整根回滚、保护表零写尝试、writer不变和有限动态范围闭合仍需后续授权实测。排序不能替代这些签发条件。

本次仅对仓库JSON/原字节/源码作只读核查并写本文件；未改代码、JSON、SQL，未跑pytest、未连数据库、未执行git写操作。所有所需运行证据均保持“需实测”。
