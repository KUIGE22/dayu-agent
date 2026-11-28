# P-REAL 前驱依赖图分析（r1）

- 状态：`ANALYSIS_ONLY`
- 方法：从八步安装链的入口模块出发，沿 `tests/integration/investment` 的 import 边做闭包遍历，
  解析每模块的 SQL 资产常量、摘要、安装函数、数据构造函数与断言数
- 脚本：`workspace/tmp/preal_dep_graph.py`（可复现）
- 原始数据：`workspace/tmp/preal-dep-graph.json`
- 结论：**修正 `preal-predecessor-installer-plan-r1.md` §1 的资产数量估计**

---

## 1. 核心数字

| 指标 | 方案初稿估计 | **实测** |
|---|---|---|
| 闭包模块数 | ~10 | **73** |
| 去重 SQL 资产 | 20 | **75** |
| 生产不需要的模块 | 未识别 | **17** |

**资产数从 20 涨到 75，是本轮最重要的更正。**

---

## 2. 模块分类

| 分类 | 数量 | 生产是否需要 |
|---|---|---|
| 资产+安装 | 20 | **需要**（核心） |
| 仅资产 | 33 | **需要**（提供 SQL） |
| 仅安装 | 3 | **需要**（安装逻辑） |
| 仅数据构造 | 14 | **不需要**（造合成行） |
| 仅断言 | 3 | **不需要**（只做校验） |

**56 个模块需要处理，17 个可以丢弃。**

---

## 3. 可丢弃的 17 个模块

### 3.1 仅数据构造（14 个）

这些模块的函数生成合成业务行（Job、ARC、费用、评估记录），生产安装不需要：

```
buy_fill_economic_fixture
o15_admission_history
o15_fill_history
o15_fill_manifest
p09_native_billing_conflict
test_b0_f0_predecessor_backfill
test_b0_f0_predecessor_lineage
test_b0_native_assessment_lineage
test_b0_o44_reservation_runtime
test_b0_shadow_buy_digests
test_b0_shadow_buy_fee_math
test_b0_shadow_buy_market_fee
test_postgres_candidate_promotion_auth
test_postgres_jobs
```

> **注意：** 这些模块被闭包包含，是因为安装模块 import 了它们取常量或辅助函数。
> 丢弃时需确认没有别处依赖其模块级常量。

### 3.2 仅断言（3 个）

```
test_b0_f0_authority_roles
test_b0_o44_replay_runtime
test_b0_settlement_job_enqueue
```

---

## 4. 75 个 SQL 资产的分组

按路径模式归组（完整清单见 JSON）：

| 组 | 典型文件 | 说明 |
|---|---|---|
| `buy-admission-*` | 15 份 | 买入准入链 |
| `buy-fill-*` | 12 份 | 成交链 |
| `shadow-fill-*` | 9 份 | 影子成交配置与来源 |
| `staged-o15-*` | 5 份 | O15 结算 |
| `staged-o20-*` / `staged-o3x-*` | 6 份 | O20/O31/O32 守卫与写入 |
| 编号序列 `0xx_*.sql` | 7 份 | 基础 schema / codec / auth |
| `full88-*` | 2 份 | 原生 schema bootstrap / codec |
| 其他单件 | 19 份 | `p1.sql`、`phase.sql`、`q03-q06.sql` 等 |

**其中 `p1.sql` 被 4 个模块引用，是闭包内复用度最高的资产。**

---

## 5. 对方案 A 的修正

### 5.1 工作量重新评估

| 维度 | 初稿 | 修正 |
|---|---|---|
| 需处理的模块 | ~10 | **56** |
| 需固定的 SQL 资产 | 20 | **75** |
| 可丢弃 | 未识别 | 17 |

**这不是"写一个安装器"，是跨 56 模块、75 资产的依赖治理。**

### 5.2 一个有利的发现

57 个资产中有相当部分**只被单个模块引用**，意味着它们的搬迁是独立的、可分批进行的。
按组（buy-admission / buy-fill / shadow-fill / staged-o15 / staged-o20-3x）分组推进，
每组可以独立验证。

**这让方案 A 从"一次性大工程"变成"可分阶段的工程"。**

---

## 6. 仍未解决的

| # | 项 | 说明 |
|---|---|---|
| 1 | P1/Q01 更早前驱 | `o28_research_parent.py:56` 提到"原 P1 已有 Q01"，但 `p1.sql` 已在闭包内，需确认是否还有更早的 |
| 2 | 程序化 DDL | 步骤 4 的 `_CREATE` / `_POLICY_DDL` 等是运行时构造，未体现在 75 个文件里 |
| 3 | 两个 `=False` 参数 | `install_genesis_codecs=False` / `install_cost_codecs=False` 的实际影响未实测 |
| 4 | 模块级常量的跨模块依赖 | 丢弃 17 个模块前，需确认没有别处依赖其常量 |

**第 2 项意味着 75 不是最终数字**——程序化 DDL 物化后还会增加。

---

## 7. 建议的推进方式

按资产组分批，而不是一次全做：

```
批次 1：基础层（0xx_*.sql 7 份 + p1.sql + phase.sql）
批次 2：O15 结算（staged-o15-* 5 份）
批次 3：O20/O31/O32 守卫（6 份）
批次 4：buy-admission（15 份）
批次 5：buy-fill（12 份）
批次 6：shadow-fill（9 份）
批次 7：其余单件（19 份）
```

每批独立验证"装得上 + ACL 对 + 回滚干净"，再进入下一批。

**批次 1 是硬前提**——其余全部依赖它。

---

## 8. 本文件不做的事

- 不写安装器
- 不声称 75 是最终资产数（程序化 DDL 未计入）
- 不判断各批次的实际工时
- 不替代 owner 对方案 A 是否继续的裁定
