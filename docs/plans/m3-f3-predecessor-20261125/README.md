# F3 正式前驱工作单元：阻断证据与最小替代

> 历史结构审计，非当前 M3 安装门禁。owner 后续裁定将 M3 安装与 Q60 存在性解耦；
> 下述“同库安装完整 Q60 闭包”的阻断仍成立，但已不再是 M3 0009 的安装前提。
> 当前实现与正式迁移证据见 `docs/reviews/m3-f3-decoupled-install-20261125.md`。

## 裁决

**状态：`BLOCKED_F0_AUTHORITY_EXTENSION_REQUIRED`；F3 未完成。**

按 owner 本工作单元要求第(6)条停止。不修改 F0 文件、既有 revision 或摘要，不删除任何校验，不放宽 ACL。
未将诊断链接入 init；没有声称干净安装、重复安装或完整安装器中段回滚已通过。
S4/S5 收口与后续 F4/F5 暂不推进；F4-b 的生产消费接线也仍未完成。

根因不是闭包“大”、Q01 重名或单纯安装次序，而是 **F0 已签发端点的完整目录与 authority 闭集不允许同库新增这批对象**。

## 可重现结构清单

`structure-manifest.json` 固定原始来源、字节长度、SHA-256、表集合、完整 FK 可达性路径、各 FK 原字节摘要、
全部选中源块的原编号顺序和拼接摘要。审计器只读取并打印/比较 JSON，不执行、生成安装 SQL 或修改文件。

- P1 原件：88 表、401 FK；Q60/Q68/Q69 结构闭包为 **68 张 P1 表、5 张既有父表、316 条 FK**。
- 原顺序结构投影为 **2610 个源编号块**。它包含原约束、索引、RLS/ACL 声明，**不是经过批准的执行顺序**。
- 原件 SHA-256：`e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac`。
- 清单 SHA-256：`f3bdce0ba771fe4e13461d662d2a5a700746a095a77fad72eae28609b5fda0b2`。
- `installable=false`、`execution_plan=null`：不能用结构投影冒充原生 guards/roles/codecs/writers 的完整安装闭包。
  诊断 parent-delta/bootstrap 仅登记作不可执行参考，绝不作为正式前驱。

运行目录为仓库根目录；归档父目录可显式传入，不需要复用开发机 DSN：

```bash
source .venv/bin/activate
python -m utils.audit_m3_predecessor_closure
python -m utils.audit_m3_predecessor_closure --archive-root /path/to/archive-parent
python -m utils.audit_m3_predecessor_closure --print-manifest
```

归档缺失或任一输入原字节摘要漂移即失败。默认使用当前仓库的相邻归档父目录。

## 精确阻断点

### 1. 必须经过真正 F0 的 Q01/ARC

原 P1 的短路径之一：

```text
Q69 human_decision_brief_precedence_traces
  -- P1:2351 fk_brief_trace_safety_incident --> human_decision_safety_incident_receipts
  -- P1:2415 fk_safety_host_outcome --> agent_research_invocation_results
  -- P1:2160 fk_invocation_result_generic_outcome --> agent_run_outcome_commits (Q01)
```

Q01 的 P1:2044 `fk_generic_outcome_correlation` 需要 ARC 的
`original_invocation_attempt_id/fence/token_sha256` 精确列组；原 0008 不具备该列组。
只拿 P1 建表与 FK 直接安装会失败，不能靠删除 FK 或替换 lease/ARC 守卫解决。

但 **Q01 无需重建**：独立只读比较确认其18条核心建表/约束/索引 DDL 与 F0 来源同源（归一化空白后相同）。
正确方向是复用真正 F0 已安装并核验的 Q01。F0 `_f0_outcome_schema.py:92` 的初装准入要求 Q01 不存在，
因此先创建诊断 Q01 再执行正式 F0 也不可行。

### 2. 即使复用 Q01，F0 I 态仍拒绝新增表/函数

- `_f0_baseline_relations.py:154` 扫描整个 `dayu_platform` 与 `public.alembic_version`。
- `_f0_baseline_relations.py:339` 要求 B 基线的完整表集合精确等于原集合。
- `_f0_installed_receipt.py:225` 在 I 态目录复核中查 `expected.get(name)`，未知平台表立即拒绝；
  函数 OID 集合也在该文件的 `_original_routine_rows` 与末端集合比较中闭合。
- `_f0_alembic_admission.py:137` 对查询/同头重跑仍调用 `_assert_current`；0010 I 态重新核对原安装回执，
  不会因“已经装过 F0”就跳过。

因此，仅新增一张真实 Q60 已足以与旧 B 目录校验冲突；同理，新增这批表后不能再满足旧 I 态的完整目录命题。
后一句由冻结校验源码和独立静态复核证明，**没有伪造 I 回执或声称做过实际 I 态安装验收**。

### 3. 另有正式 DAG 与 authority 闭集

F0 `_f0_alembic_admission.py:134` 的 head/target 是闭集；
`_f0_alembic_source.py:223`、`_f0_baseline.py:475` 只允许原八文件加唯一 F0 扩展。
当前 M3 0009 与 F0 0010 都继承0008，共用 `public.alembic_version`，不能靠并排登记变成合法联合图。

只把 M3 版本表分离仍不能解除第2项。F0 authority/history 的 I 态还核对 F/E 角色依赖；
给这些原角色新增对象所有权或权限也不能静默通过。

另有预存工作树漂移：`_migration_lock.py` 的冻结身份为6603字节/`67b91943…`，当前为6907字节/`5ad4ce45…`。
本单元未修改它，也未更新原冻结摘要；这必须另行修复，但**不是上述目录共存根因的替代论据**。

## 真实 0008 反例与回滚证明

新测试复用 `_original_cluster`，逐个运行八份真实 Alembic revision；没有 stamp、诊断 bootstrap、
假父表、假 authority 回执或测试白名单。源块执行前重新验证 P1 摘要。

1. 在原迁移锁与单一根事务中执行 **P1:62 完整真实 Q60 建表原字节**，调用原 `capture_f0_baseline_receipt`。
   原校验拒绝；根事务退出即回滚。完整 F0 基线规范目录字节、0008头保持不变。
2. 在原迁移锁与单一根事务中执行 **P1:3 真实 Q01 建表和 P1:2044 原 FK**。
   缺原 ARC 权威列导致42703；根回滚后同样逐字节核验 F0 基线规范目录与头，无 lease/ARC 改动或权限补丁。
3. 重复计算清单与读取原目录，字节一致；**这是审计重放，不是重复安装成功**。

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_m3_predecessor_closure_audit.py -q
python -m pytest tests/integration/investment/test_b0_m3_f3_formal_boundary.py -q -s
python -m pytest tests/investment/test_architecture_boundaries.py -q
pyright utils/audit_m3_predecessor_closure.py \
  tests/cli/workspace_migrations/test_m3_predecessor_closure_audit.py \
  tests/integration/investment/test_b0_m3_f3_formal_boundary.py
git diff --check
```

实际反例输出：

```text
F3_Q60_VS_F0_BASELINE: REJECTED; root rollback, original head/catalog bytes unchanged
F3_Q01_VS_ORIGINAL_ARC: REJECTED 42703; root rollback, original head/catalog bytes unchanged
F3_AUDIT_REPLAY: byte-identical; installable=false; NOT an install acceptance
3 passed in 3.41s
```

最终合并执行：

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_m3_predecessor_closure_audit.py \
  tests/integration/investment/test_b0_m3_f3_formal_boundary.py \
  tests/investment/test_architecture_boundaries.py -q -s --tb=short
```

实际输出与其它检查：

```text
288 passed in 8.81s
0 errors, 0 warnings, 0 informations
M3_STRUCTURE_MANIFEST: PASS; frozen closure matches; installable=false
FROZEN_SQL: 17/17 PASS
DIFF_CHECK: PASS
INDEX unchanged (empty)
```

288项明确分为解析9项、正式基线阻断/回滚反例3项、未改白名单的架构276项。不存在正向安装成功用例。
独立只读复核另行重算68/5/316/2610及全部来源/建表/FK/投影摘要，未发现具体错误；未代替本机 PG 运行验收。
脚本位于 `utils/`，按仓库约束不要求覆盖率；这些测试只验证审计与阻断反例，不提供 M3 安装成功证明。
现有测试手册的 M3 起库限制仍属实，本单元未改其既有内容。

## 最小可行替代

**同库目标不变时，最小前置工作是新的 F0 共存/后继治理契约**：

1. 保留现有 F0 revision/摘要为历史真源，复用已核验 Q01及既有 lease/ARC 原身份，不替换守卫。
2. 明确联合 DAG 或独立版本表、合法新 authority 前沿/历史迁移；不能把0009伪装为旧 F0 合法头。
3. 固定“原 F0 投影逐字节不变＋精确允许新增对象全集”的联合目录、角色依赖与权限证明；
   这是新治理命题，必须显式获批，不能复制 checker 并过滤未知表冒充原 F0 检查通过。
4. 该新契约获批后，才冻结完整 guards/roles/codecs/writers 前驱资产，做单锁根事务 init 安装及三项正向验收。

若坚持现有 F0 校验命题完全不变，只能重新划分数据库/角色边界并设计跨存储证据交付；
独立实例边界比同实例复用 F/E 角色更明确（角色共享依赖扫描跨库）。这不是原同库原子 M3 链的即插即用替代，
不得以此宣布当前 F3 目标完成。
