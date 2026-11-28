# 双笔 ACTUAL 与 V9 签名恢复聚合复审

## Findings

未发现实质性问题。独立复审 **PASS**，开放 H/M/L **0/0/0**。

## 冻结范围

- 工作单元基线为已接受的 M1 提交 `7f79895abdb52ed4d3e65a416b668204682de5e2`。直接子提交 `9533ec4f05aa7b8c8788b2b94244de221beea69e` 只加入批准计划，tree `8410d54d63a9f8bf342a9e74e7b70f3e58a54b52`，计划 SHA-256 `0f06025366ca4eb7cf58d5e73b02b1eccfa980bf38ce80664e5f835128e2ad6a`。已接受源码提交为 `ba21b93fc3ff5c01d7ad7700c27aff92848ddf9c`，tree `bb58b8fea66c7528d8304f9780dec104d24e7e71`。写入评审前工作树干净。
- 源码提交相对计划提交的 binary diff 与运行前冻结补丁逐字节相同，SHA-256 `2139720f7e1f0ad505f95b5516d1a0372079f297bc9293954ee134422cd45925`。范围为七个集成测试与夹具 Python 文件及 `tests/README.md`。相对 M1 基线再多一份计划。独立核对八个基线 blob、43 个固定只读来源，以及候选清单中的全部 52 项与最终 blob 或物理归档的字节等值。Ruff、Pyright（零错误、零警告）和精确四节点收集通过，全范围 `git diff --check` 通过。 [批准计划](plan-20261119-native-mixed-actual-v9.md)

## 隔离 PostgreSQL 验收

Linux ARM64 PostgreSQL 16.14 上按计划执行四个精确节点。每个节点各用独立的空 PostgreSQL 集群，四项通过，零跳过。

| 用例 | 通过 | 用时 |
| --- | ---: | ---: |
| 新混排 `citation-rejected-buy-outcome-actual-v9` | 1 | 817.53 秒 |
| 原混排 `citation-rejected-buy-outcome` | 1 | 743.00 秒 |
| 原单调用 ACTUAL `signed-decrease` | 1 | 13.63 秒 |
| 原 V9 `stop-before-sample` | 1 | 36.42 秒 |

独立重算回执 SHA-256 `4af1dc47c7eb0312ea8240d9e303f2003b20e10422a1f0365a89a71c2136bca1` 及全部 61 个具名文件的摘要。逐项对回节点、预检与事后候选清单、完整日志和退出码，各节点及 runner、cleanup 均为 0。先决原生回执 SHA-256 `acdaf7ff68bc17a5356c6adc71f13010c575cb5f81fe84ae7d33891b8d3b5bfe` 一致。固定虚拟机镜像、PostgreSQL OCI 归档、bootstrap 和 original395 在本次复审中再次核验。 [原生验收回执](<../../../f0-quiescence-resume-plan-20261118/native-mixed-actual-v9-r4-native.DbawUL/validation-receipt-20261119.json>)

## 主链与失败路径

- 新节点验证同一个经原研究 CLI 安装的物理数据库，管理和应用使用不同后台连接。真实研究 Worker 续接两个已提交 O01，BUY 的引文摘要错误令 A1/A2 原 O29 回退，SELL 的 `VALIDATED/USABLE/REJECT` 令 A1/A2 走风险降低；Q0 沿独立基线。原 O29、C0、O27 和真实执行／结算 Worker 在同库封存并成交。最终新物理连接的 `REPEATABLE READ READ ONLY` 事务把原 Job 终态回执、Q29/Q31/Q34/Q39、Q65、提案行、风险决定及实际成交逐笔对回，并核对原 O15 在 Q15 写入前调用 O44。 [混排入口与回读](../../tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py#L1142)
- 两个独立 Q32 OBSERVED 来源、provider account 和 operation 经原 O31/O32 分别从估算 4 推进到实付 3，差额均为 −1。消费完整 MATCH gen2 参数的应用直调仍被拒绝。预算范围使用完整账户、期间及预约身份，比较另一笔账户的完整余集和每次重放后的整租户快照。Q52 同调用前驱、Q86 全局有序 0 至 4 及 Q87 尾键分别核实，Q70/Q71/Q88 截点只取两笔 ACTUAL，合计 6。测试保持经济账本前后像一致。 [费用写入与父链](../../tests/integration/investment/test_b0_o26_eligible_preproposal_sources.py#L1653) [作用域与重放](../../tests/integration/investment/test_b0_staged_billing_actual.py#L283)
- Q02 发布前镜像原 THRESHOLD/BRIEF 规则，按原 Genesis8 八源封存。首个 Q53 前完成原账本与独立 V9 审批。应用越权、错误 registry／Q68、孤立 trace 各走原拒绝路径；发布后丢失真实提交响应，换连接重放。两条实际账单来源转入同一 Q68/Q72。V9 的类型化 COST_SET 见证由同键 Q70 原像复算，观察值为 6、原门槛为 1，原 E02 与独立 facts／first-match 一致。原 V9 仍为 `REVIEW_REQUIRED`，执行、激活和写券商标志均为 false。 [镜像规则](../../tests/integration/investment/o08_native_buy_genesis_profile.py#L193) [原审批与发布](../../tests/integration/investment/mixed_billing_brief_fixture.py#L243)
- 冷读限定同一评估的 Q53/Q68/Q69，每表恰好一行。实际 trace digest 逐项绑定 canonical manifest 及最后命中的摘要，Q09 原 bytes、阈值域摘要和 BRIEF 原始摘要独立回读。沿原应用和合成签名入口验证普通 ACK、直接会话 ACK、HMAC ACK 和三个互异的签名决定。签发和应用提交响应丢失后换后端恢复，最终六个操作沿完整 Q53/Q68/Q69、actor、token、session、approval 和 issuer 对回。旧混排仍走 V7，原单调用范围和 V9 原规则均单独通过。 [同键冷读](../../tests/integration/investment/mixed_billing_brief_fixture.py#L424) [测试说明](../../tests/README.md#L181)

## 修订与隔离清理

- R1 在 R2 冻结并独立复审后受控停止。R2 首个原生节点在 V9 发布后把类型化 Q72 COST_SET 来源摘要误当成原 Q70 摘要。R3 复算原类型化摘要，完成发布和普通／签名恢复后，在独立冷读中访问了原 Q09 行没有的派生 `policy_bytes_sha256` 字段。R4 按原 V9 契约从 Q09 真实留存字节复算 SHA-256，并比对内嵌策略字节及其摘要。R2 至 R4 的修订保持同一原判据和提交路径。前三轮清理各为 0，R4 的四项原生验证均已完成。
- 运行前后容器、网络及数据卷快照逐字节相同。容器和数据卷为空，网络保留三条默认记录。原 profile 清单和默认 Docker context 前后相同，guest 首尾验证无宿主共享挂载。独立查询确认专用 `mixvd6` profile、Lima 实例、其孤立附加磁盘及专用 Docker context 皆已移除，主机本次 pytest 临时根也已移除。

## Open Questions

无。

## Residual Risk

上游 PRIMARY 的 C1 用量和评估输入、行情、账单和身份均为合成数据。真实通过的是原 Worker 对已提交 C1 的续接、原模拟成交／结算／计费、V9 发布与同键签名恢复。G2/G4 下真实 Host 的首次启动和准入、真实模型及账单供应商、生产部署、券商或资金操作仍在本次验收范围之外。

复审记录时间 `2026-11-19T12:48:39+08:00`。
