# F0/O15/B5 原生验收拓扑补充

本补充替换已接受 r2 第 68–76 行把混排、两租户 deadline 和代表单笔发布叠加在一个实际数据库的验收约定。F0 升降迁移、父表锁和写入边界、保留前沿、源码、已有独立回读以及其余审查要求继续按 r2 执行。实施比较基准为 `d9402c2edad20c6d3d680e84ef083c5f64b9f166`，r2 SHA-256 为 `9b8e5aca8bdb3c97ccacd7a6df50ad9d3de11ed37ce3529bb2b2695e0416d5d8`，最新 coinstall 代码审查 SHA-256 为 `3284cf500fc3f18c98b73c332bd753fb287aa86ea06c9e52ea89460e817427ad`，其未关闭 H/M/L 为 `0/1/1`。 [已接受 r2](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/f0-parent-lock-only-boundary-plan-20261118-r2.md) [同库代码审查](/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/f0-parent-lock-only-coinstall-code-review-20261118.md)

## 原生失败与范围裁定

总控原生运行 `46043` 用时 818.17 秒，1 通过、1 失败。长用例先通过原混排全部业务断言和 O44 留存重放，并在该 PostgreSQL 库成功安装精确的 O15 deadline SQL。之后新租户进入旧 `physical._unit_scope` 种子，直接把 Q010 的 `DRAFT` 改为 `RUNNING`，未推进 row version。前面的混排已经为整库安装原 Q010/Q012 守卫，原 `guard_q010_storage_v1` 正确拒绝，错误为 `23514/QUANT_STORAGE_PROFILE_VIOLATION`。该次长用例整体失败，故只作定位证据。

拒绝发生在两条独立业务链之间的合成数据准备。把旧种子迁移到混排已冻结的 Q010/Q012 生成模板，将额外引入另一套实验初始化和状态推进校验，增加重复的合成建模。原任务要求在隔离 PostgreSQL 中验证完整 RESERVATION、O15 外层 ACK，以及其后的 F0/B5。使用同一真实 CLI 底座为每条完整业务链独立起库，可以验证各自的同库因果链，也保留混排完成后 deadline SQL 在原混排守卫存在时实际合装的证明。

## 三条原生验收

三条路径均独占 PostgreSQL 16.14，各自从空库用同一 `installed_research_pg` 和真实命令 `python -m utils.install_shadow_research_staging` 建立底座，验证固定整包 stdout 摘要 `951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac`、四条父表 guard 的实际角色/定义，以及原目录 pin。每条路径内所有应用、SYSTEM、审核者、原写者及独立冷读连接须绑定该路径同一数据库名/OID、实例身份，核对实际角色或后端 PID。用独立数据库出具独立验收回执。

| 路径 | 同库验收范围 |
| --- | --- |
| 混排及后置 deadline DDL | 现有 `test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5` 内运行已采用的 `citation-rejected-buy-outcome`。真实 research、execution 和 settlement CLI 接通原混排，核对实际 BUY、SELL、无效果及不合格成员、原混排 outcome、评估、brief 和 app ACK。沿原 Q15 CAS 观察器核实 O15 调用 O44 在 CAS 之前。用原持久 `pre_e_bytes` 从独立连接重放三个臂的原 ECONOMIC、LOT、CASH 与 QUANTITY RESERVATION，读回各父身份、交易头和经济行不变。在**同一个混排库**接现有 `_install_deadline_lanes(..., mixed_prepared=True)`，逐项安装原 proof/visibility、witness、atomic/commit、release 和原 guards。冷读原混排业务行和加装目录，对照其原固定 SQL 与策略/trigger；混排后置 deadline DDL 路径止于这组证据。 |
| 两租户 release 与 deadline ACK | 现有 `test_coinstalled_deadline_preserves_sql_and_rejects_stale_release` 独立真实 CLI 库。沿原固定依赖顺序装 O15 deadline。独立 reviewer 在后继 DDL 前为租户 A 真签发，后继 DDL 确认目录摘要变化，再由独立 reviewer 为租户 B 首签最终摘要。原 A SYSTEM 在正常入口得到 `55000/SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE` 且前像不变，保留并冷读 A 原 immutable release。用 B 原 SYSTEM 执行正常 witness、实际到期 commit 和真实提交后 ACK 丢失，断开原后端，独立物理连接按原键恢复。验证 Q02/Q75/Q78、Q21/Q48/Q77、原 Job/lease 与负向角色，分别保存 A/B 的 release 身份及最终目录摘要。 |
| 单笔 B5 从 deadline 到 app ACK | `test_b0_unit_outcome_deadline_failure.py::test_deadline_failure_enters_exact_pair_population_after_research_cli` 运行真实 CLI 变体，使用原受限 app/真实 SYSTEM 和独立 reviewer。原有效 BUY 来源、Q21/Q77、原生 deadline commit 与唯一失败事件，直接供**同一个单笔单位、同一个数据库**的失败 outcome、精确配对分母、P09 封存与真实发布使用。应用从原入口确认，使用独立后端核对 ACK 与所引用的 brief、同一失败事件和配对成员。保留旧 `shadow_v6_candidate_pg` 的对应用例作补充回归，真实 CLI 变体须有自己的原生通过回执。 |

最终候选须重新执行三条路径。汇报时按数据库和阶段匹配各自证据，分别列明完整混排、实际混排后 deadline DDL 兼容、两租户 release 与 ACK，以及完整单笔业务链的通过状态。

## 审查收口

- 代码审查 M1 采用上表的完整单笔真实 CLI 链及完整混排链关闭。三条用例均通过前，该项仍开放。
- L1 要求混排后置 deadline 安装遇已装 Q02 时严格验证原 `BEFORE UPDATE OR DELETE` 的全部 UPDATE 列范围。检查 `pg_trigger.tgattr` 为空或逐字匹配现有完整 trigger 定义，同时保留同源正文、角色/ACL、事件位、目标关系与 ALWAYS 验证。负例在原生隔离库构造 `UPDATE OF state OR DELETE` 的同函数、同名触发器，须在复用 Q02 前拒绝，保存负例回滚与原定义的读回。
- 原混排 Q010/Q012、Q02 等实际守卫照常启用，冻结 SQL、O44 和 O15 正文及 O44 在 Q15 CAS 前的顺序按原 pin。运行触及模块的 pyright、目标 pytest 及 `git diff --check`。最终采集基准 HEAD、实际差异及新测试摘要、完整/子包固定摘要、三条命令与测试结果、各自库和角色身份、真实源 OID/摘要及独立冷读。由总控对最终候选重新独立审查，H/M/L 达到 `0/0/0` 后按原验收门继续。
