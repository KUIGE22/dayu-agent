# O16 R4 独立计划审查

**结论 FAIL，开放 H/M/L 为 0/2/0。** 本结论仅适用于 R4 SHA-256 `7f8f8a2c21f5cd3136d190f24876b6b0709ab7c94107381991be854c11f9e6ac`。独立确认 R3 只锁策略对未来混合执行的兼容性缺口。R3 精确的 100 个列 ACL 前像及原生只锁证据要求仍成立。

## 复核原 O15 写入

原 C9 SQL SHA-256 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`。`_normal_settlement_effect_v1_internal` 为 SECURITY DEFINER 并在 12997 写 Q17，13006 将其 owner 设为 `dayu_platform_function_owner`。`_normal_settlement_economic_v1_internal` 同为 SECURITY DEFINER 并在 13109 对 Q15 执行经济头 CAS，13130 将其 owner 设为同一角色。两者均撤销 PUBLIC 和普通 app/audit/executor 直接执行权限。原 writer 与 O16 原开仓锁的有效角色相同。按实物前像，A–D.1 时该角色在 Q15/Q16/Q17 上无 UPDATE。未来混合阶段取得审定原 writer 权限后，无条件 `WITH CHECK (false)` 会拒绝这两个真实写入。 [原 Q17 更新](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql:12997>) · [原 Q15 CAS](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql:13109>)

## 开放事项

### M1 · 除 O16 外的会话全部通过新增策略的写检查

R4 的 `SESSION_USER <> <O16 login>` 在另外每个登录上均为 true。配合新持久 `UPDATE(row_version)`，原租户策略及共享 SECURITY DEFINER owner，这会在 A–D.1 允许其他会话实际变更列。R4 的正向 sentinel 明确要求证明该能力。安装阶段尚无经鉴定的适用原 writer 身份或全共享 owner 调用图，无从据旧 ACL 限定这个新增能力。用身份判定确实可区分真实登录，正确绑定 O16 的 name/OID 也无法缩小所有其他登录的允许集合。 [R4 谓词](o16-runtime-plan-r4.md#精确-sql-与身份) · [真实权限前像](privilege-probe/physical-privileges.json)

A–D.1 保留 exact 只锁及默认拒写，并显式锁定该权限形态与混合 producer 的安装边界。D.2 依 R2 单独提交审查和原生前像，在同一受保护配置事务中原子地替换实际必需表上的 restrictive 写谓词，同时装入已审且仅对应原 writer 的业务写权限和 exact 原端点。新谓词基于正向授权的真实 `session_user` 和绑定 name/OID，原租户 RLS 仍生效。该阶段核实后反投影到旧三条固定谓词和 ACL，继续从实物重算旧 marker。保留原 O15 在 Q15 CAS 之前调用 O44 的顺序。其他原会话、O16 或缺绑定会话均不获得扩大后的权限。允许使用新的已冻结方案关闭此项。 [R2 混合阶段边界](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/docs/reviews/shadow-o16-cohort-20261120/o16-runtime-plan-r2.md:15>)

### M2 · 跨物理连接的 sentinel 缺少可见的目录生命周期

R4 在独立真实登录测试临时新 SECURITY DEFINER sentinel，且描述其函数/EXECUTE 存在于临时验收事务。一个连接中尚未提交的函数和授权无法被另外独立核对 `session_user` 的连接调用。若 R4 以后保留 sentinel，使用可丢弃的隔离数据库单独提交测试支持对象，分别由实际认证登录连接运行，业务更新均回滚，并清除测试对象或整个该数据库。生产兼容性仍须在未装 sentinel 的状态下完成；阶段授权实装后，真正 O15/O44 和解析到的原事务必须走正常入口。 [R4 会话断言](o16-runtime-plan-r4.md#三种真实会话断言)

本次复核读取冻结计划、原 SQL 及既有 PostgreSQL 实物证据。仅写本报告。
