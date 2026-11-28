# P09 O42 观察时钟接续设计

P09 V3 有限采纳记录 `v7403a` 的 SHA-256 为 `b89f2fde63e2e8506f5c8b0bd19c487d727b69d9e42cdf88bbec4e3330f3a411`。其规范 `v7400a` 的 SHA-256 为 `c4146bf6f4eb63769cfca6a6c086b01c91aae94b815b0601bd1eaec00c34610e`。本文依据 `$.newRule.observationTime` 和 `$.newRule.projections.input68` 记录可验证的接入边界。采用范围为设计接续。

## 三个时间字段

| 字段 | 已绑定的来源 |
| --- | --- |
| Q53 `as_of_at` | 原 O33 经济估值时点。Q53 及其 Q85 账本截点继续固定整个经济评价、成本和回报窗口。 |
| Q68 `settlement_observation_cutoff_at` | P09 的 O42 当前观察时间。在同一事务中先锁 Q09/Q53、再锁 Q79、最后锁 Q82，核验来源截点后独立取一个 PostgreSQL `clock_timestamp()`。新封存的 Q68 `created_at`、`sealed_at` 和该时间相同。Q72 的 `oc_observed_as_of_at`、age、overdue 及恢复成熟度使用此值。 |
| Q75/Q78 `created_at` | 原 O15 锁后取样并在同一写入操作复用。Q21 第一次经济终态的 `closed_at` 对应真实终结 Q75 的 `created_at`。经过委托的 Q48 仍保留首次交接时点。P09 另要求新终结 Q75 的 `business_effective_at` 与该 O15 样本同值，以及新事件时点不早于 Q78 前驱。 |

冻结原 O15 在 `original395-native-order.sql:13085` 获取锁后时钟，在 `:14424` 写入 `created_at=t`、`business_effective_at=original_available_at`，并在 `:13156` 的历史人口核对中要求后者按原规则保留。原 C9 生产者证据 `proof-contracts.md:105` 明确保留这两个字段的独立含义。两者可以在实际延迟结算时取不同值。P09 对新终结事件的时间等式与这条原 O15 路径不相容，旧历史应保留原事件及其摘要。后续 P09 来源若使用新终结事件，需对应已采纳的 P09 写入合约和版本来源。

## O42 共装接口及事务边界

- 维持现有 O42 输入定位形状 `(tenant, experiment_id, experiment_version, experiment_config_sha256, outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256)`。入口继续仅供可信 SYSTEM 调用，并要求 REPEATABLE READ。按独立选定、版本固定的部署配置区分旧 `seal_human_decision_brief_inputs_v1` 和拟议的新观察版本。客户端只提供定位字段。版本选择不由请求正文、时点或命中的行推断。
- 维持旧 Q68 唯一性 `(tenant, experiment, version, config_sha, horizon, evaluation_version)`。旧评价直接按旧版本完整读回。新版本仅给尚未封存、经原 Q88 规则分配的新评价首次封存。保留旧辅助函数、已有 Q68/Q72 行和旧 Q60 验证路径。现有 Q68/Q72 版本列可表达新格式，同一评价键只保留一份。
- 复用 `_capture_brief_settlement_cut_v1(common)` 和 `_capture_brief_incident_cut_v1(common)`。保留现有 Q09、Q10、Q53、CostSet 锁与来源校验，并按 Q79→Q82 顺序捕获。复用原 Q75/Q78 以及 Q81 历史前缀核对、归属和反向人口验证。捕获 Q79/Q82 后完成两边核验再取一次观察样本。验证样本不早于 Q53 `as_of_at`，且不早于纳入的每条 Q75 和 Q78 的 `created_at`。验证 P09 所规定的来源时间、前驱顺序和终结事件规则。时间倒退、未来条目和不可证实来源拒绝整笔写入。知识人口只由完整截点键、ordinal 和摘要决定。
- 在新 O42 内部把真实观察样本显式传给版本化 continuation/pending source reader、Q72 行构造和 P07 recovery/epoch 评价。旧 V1 在 `human-brief-input-seal.sql:27,113,321,328,344,416` 依赖 Q53 `as_of_at` 或多次时钟，`human-brief-continuation-items.sql:193` 还将观察限制到原截点。新版本的 Q68 owner 守卫、Q72 提取器、输入摘要和消费侧校验需同步处理新时间含义。保留 Q76 原经济截点证据和 Q72 所引用的 Q76 身份与版本。
- 同一个 O42 原子事务完成最终输入与事件人口摘要、Q68 DRAFT、完整 Q72 和 Q68 SEALED CAS。O42 函数体是一次真实取样的来源，Q68 绑定观察时间、两个持久知识截点和人口摘要。新路径使用专有 owner 权限与强制租户 RLS，保障调用者无法供应任意样本。DRAFT 与 SEALED 验证保留同一取样值。正常重放与 COMMIT ACK 丢失恢复读取同版本保留行、原样本及原秩界，不重新取样、分配键或读取后来知识头。同评价并发未知提交按原事务隔离语义重试并回读。

## 原事件时钟来源的历史证据

原 O15 的首次取样可由冻结原函数体、锁序、保护角色及同事务 Q75/Q78/Q21 已提交字节证明。若以后审查兼容旧终结事件，可考虑附带原事件见证，绑定完整 Q75 身份和摘要、对应 Q78 截点、Q21 终态、原写入者函数/部署摘要、租户和受控写入事务。写入时实际获得同一时钟和作者身份的持久见证，与事后查读现存 Q75 字段有不同证据强度。事后仅能证明查读到的字段与持久来源相符。

见证可供独立复核原 `created_at` 是否适合某个后来兼容规则，仍不能给旧 `business_effective_at` 赋予 P09 新写入者的语义，也不能充当另一笔 O42 事务的重新观察。P09 自身没有为此增加物理表或列。拟议 O42 路径使用原有 Q68/Q72 列，P09 严格模式对不满足其终结事件来源约束的旧截点保持拒绝。

## 最小隔离验证矩阵

| 用例 | 所需证据 |
| --- | --- |
| 新同截点封存 | Q09/Q53→Q79→Q82 锁与复核后取得 PG 样本。Q68 三个时间同值，Q72 observation 同值，Q53/Q85 原截点保持，Q68/Q72 内容摘要由独立读回重算。 |
| 锁等待、未来条目及时间倒退 | 真正阻塞 Q79 或 Q82 后解除，观察样本落在最终成功取锁之后。源创建时间越界、前驱回退及错误锁线均拒绝，保留旧截点，无半封存台账。 |
| 事件合约 | 原 O15 延迟结算证明 `created_at` 与 `business_effective_at` 可不同，P09 严格读入拒绝。采用原生 P09 终结事件时另验证锁后共同样本、终结与 Q78 前驱严格绑定。 |
| 知识顺序及未结义务 | 追加回填事件后重放原 Q68，后继 ordinal 始终不可进入原截点。age 对未来可用时间取零，SLO 等号不超时而 deadline 等号判超时。Q76 原经济时点与 Q72 新观察时点各自保留。 |
| ACK、并发和授权 | 真实 COMMIT 后丢失 ACK，独立连接从原评价恢复完整等同字节，后续头推进不改变已封存结果。应用直接调用、越租户、混用旧/新版本和伪造样本均拒绝。 |

现有 SQL 和历史原件保持原字节。此次只提交设计文档，部署及对应的 PostgreSQL 验收未安排。
