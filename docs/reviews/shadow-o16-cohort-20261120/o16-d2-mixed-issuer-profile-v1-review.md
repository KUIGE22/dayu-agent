# O16 D.2 混合发行档案原字节复核

**canonical 前像 PASS，开放 H/M/L 0/0/0。** 本结论仅适用于下列身份字节、域摘要与原生回滚来源。正式 D.2 装配、原配置发行、来源闭包与激活继续待验。

| 证据 | 独立重算 |
|---|---|
| 混合档案原字节 | 948 字节，15 个原字段，排序紧凑 UTF-8 JSON，无尾换行。SHA-256 `2381799d9987647c108ee63a62bac4d3ab52fbc92754a5747f13b5451e3ad580` |
| 混合发行身份 | 原 `DAYU_SHADOW_FILL_ISSUER_PROFILE_V1` 加 NUL 再接原字节，SHA-256 `db7bccb0d30cc56b4777ba087a0d717e8328d305a16264752480a87357668d70` |
| 原 combined 身份 | 从正式 Q0 源提取原前像并重算，SHA-256 `474582eca928ed78ba882bf0fdc947686d62616e0740aad7a8d6a5e9e1e55b2f` |
| 原生来源 | 回滚回执 SHA-256 `8b8a3648d109015f81ca21fe8fe5593941ab088fe082e06f32a6b3af7daa66c2`，V2 有序清单 SHA-256 `d9383af7a00c2ddf64be8527e0d4a0150bd852394ced5f1f21d3d1c99ad357ab`。89 个条目的 ID、mode、SHA 按序完全相同。装配及回滚读回 PID 不同，回滚已确认 |

[候选原字节](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/p2a-native.uI8Dtx/q0-owner-native.TaXLkQ/runtime-native.VZ10BD/o16-d2-mixed-issuer-profile-v1.canonical.json>) · [Q0 原前像](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/utils/install_shadow_o16_q0_owner.py:49>) · [回滚回执](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/p2a-native.uI8Dtx/q0-owner-native.TaXLkQ/runtime-native.VZ10BD/d2-phase-a-native.8qYSR3/attempt.VW9BKB/data/receipt.json>) · [V2 有序清单](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/p2a-native.uI8Dtx/q0-owner-native.TaXLkQ/runtime-native.VZ10BD/o16-d2-rollback-assets-v2-executable.json>)

与原前像相比，只有 `deployment_sql_sha256` 和 `producer_body_sha256` 更新。前者是第 87 项 `buy-mixed-execution.sql`，SHA-256 `0a996e51618e5911722fe607cd5d0737e0662fe9f464b56809077dd87c2c2018`。后者是同一原生装配事务中读得的 mixed verifier，SHA-256 `38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d`。原 config、receipt、profile 的 schema/name/version、发布函数、publisher、owner 和审批关系保留。配置读取、发布、审批 SQL 及第 87 项 SQL 的文件 SHA 均与实盘相符。原 mixed verifier 的派生确实包含原 combined 与 protected SELL verifier 及例程身份。原配置读取 SQL 固定成本规则、组件和选择合同。 [原 mixed verifier](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/buy-mixed-execution.sql:493>) · [原配置合同](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/plans/shadow-execution-owner-20261114/shadow-fill-config-source.sql:53>)

`deployment_sql_sha256` 承袭第 87 项具体部署 SQL 的字段含义。正式 D.2 phase marker 仍须同根锁定全有序资产、实际目录、三个 verifier 和经审 body/profile 映射。原发布结果须按本次实际合成配置的成本与选择合同、同一 publisher name/OID 和完整来源闭包独立确认。此档案保留 combined 的固定身份与旧请求语义。 [D.2 计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/shadow-business-demo.wryKIJ/o16-prereq-native.Rtzbph/p2a-native.uI8Dtx/q0-owner-native.TaXLkQ/runtime-native.VZ10BD/o16-d2-execution-plan.md:18>) · [上位 R2 约束](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/shadow-o16-cohort-20261120/o16-runtime-plan-r2.md:15>)

本次未启动 PostgreSQL 或修改工作树。
