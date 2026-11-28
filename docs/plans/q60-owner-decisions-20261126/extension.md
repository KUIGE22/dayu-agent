# 扩展（4 步）

| v5 ID | 对象及阻断原因 |
| --- | --- |
| `a015:p0002` | `public.btree_gist`，原件为 `CREATE EXTENSION IF NOT EXISTS`。扩展来源、成员及引用范围尚未证明 |
| `a015:p0564` | `dayu_platform.model_pricing_snapshots.ex_model_pricing_effective_window`，使用扩展 GiST opclasses 执行价格版本有效窗口排他 |
| `a015:p0584` | `dayu_platform.model_budget_accounts.ex_model_budget_accounts_period`，使用扩展 GiST opclasses 执行预算周期排他 |
| `barrier:p1-complete` | P1 完整目录验收门，必须满足全部声明前驱和精确目录校验，本身没有 SQL |

`extension` 标签计四条。另一个实际扩展动作 `a100:s0003` 属于未建模控制语句组，授权设计应同时涵盖它以及 `a132:s0004` 的 UUIDv5 成员 DCL。两个扩展的目标环境版本、包、现有成员、归属和有效 ACL 未核实。详见[闭包安装计划](../q60-formal-20261125/closure-install-plan.md)和 [P1 屏障的生成规则](../../../utils/check_q60_install_order.py)。

| 方案 | 风险及对保护边界、ACL、原 writers、F0 的影响 |
| --- | --- |
| A．部署方单独交付并签发显式扩展前置，Q60 在原锁下验收 | 部署与消费之间可能漂移。固定包及版本、schema、owner、扩展 OID 归属、成员/依赖和有效 ACL，验真后才允许明确的图投影和两条原约束。扩展前置有独立验收，F0 authority、守卫及原 writer 字节按原协议保护。 |
| B．在单独签发的 Q60 安装契约内纳入固定扩展步骤 | 成员及默认权限会增加目录差集，安装权限还须独立裁定。必须能在原锁和单根事务内独立核验包来源、完整对象和 ACL 差集、依赖与回滚，保留原 writer、排他语义及 F0 目录保护。 |

推荐 A。验收通过后再证明两条原排他约束及整个 P1 屏障。任何既有扩展同名、版本或成员不符时继续阻断。

**Owner 问题（是/否）**　是否由部署方先交付经精确验真的扩展前置，Q60 只验收该前置？

裁定前可从原 selector 离线列出 GiST opclasses、operators、UUIDv5 签名和消费者，整理扩展版本/成员/权限证据模板，准备同名错版本、错误 schema 和未授权成员的拒绝用例。
