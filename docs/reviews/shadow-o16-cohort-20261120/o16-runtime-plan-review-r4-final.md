# O16 R4 分阶段授权独立审查

**结论 PASS，开放 H/M/L 为 0/0/0。** 放行 D.1 的精确只锁策略和 R3 列 ACL 实现。D.2 的原 writer 身份、权限、策略以及产品写入证明仍需按 R2 独立审查和验收。

| 对象 | 核验身份 |
|---|---|
| 通过的 R4 | SHA-256 `ea6dfc4fedf07d269b99521c789fc1af86bf495db0364908c828172d7d7c71a0` |
| 精确 ACL 清单 | SHA-256 `eb6fefa40aebde1a3f960aa67b2a95aa1824847670ed4454526b81251f9dca71` |
| 原生目录前像 | SHA-256 `2743886307a29ec45ccc66863e2b11ea5d053fac4ab9b35f3cfcc10f6eff1b86` |
| 原结算 SQL | SHA-256 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` |

- **原 writer 兼容性已纳入阶段计划。** 原 `_normal_settlement_effect_v1_internal` 在 Q17 写入 settled quantity、row version 及 lineage，原 `_normal_settlement_economic_v1_internal` 对 Q15 head 执行 CAS。两函数都是同一原 function owner 所有的 SECURITY DEFINER。D.1 维持 exact R3 逐列 ACL 和三条 `USING (true) WITH CHECK (false)`，按原实物核当前这三表无既有业务 UPDATE 权及 D.2 marker。在 D.2 不扩大角色成员或替换原 O15/O44 顺序的前提下，依实际原 writer 身份和确需写入的表逐一核定授权后，在同一迁移事务替换策略并封存对应 marker。缺绑定、非申请 writer、O16 及未获准表继续拒写。 [原 Q17 更新](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql:12997>) · [原 Q15 CAS](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql:13109>) · [R4 阶段条件](o16-runtime-plan-r4.md)
- **先前 M1 已关闭。** D.1 对全部原始会话保留 RLS 拒写，计划删除了旧候选允许所有非 O16 会话通过的谓词。D.2 如用 PostgreSQL `SESSION_USER`，要求真实正向允许的 name/OID 和原受保护入口，并证明 GUC、SET ROLE、同名重建与更名无法取得身份。正式的 allowlist、完整表达式、exact writer ACL 和锁内逆投影须再核。任何尚存的 restrictive false 都不得被误认为可由 permissive policy 覆盖。 [旧候选审查](o16-runtime-plan-review-r4.md)
- **先前 M2 已关闭。** 实际独立 O16 和非特权隔离登录在可丢弃数据库使用仅测试 sentinel。测试支持对象在真实连接运行前对这些连接可见，测试写入回滚且确认全行和 xmin，支持对象随后清除。D.1 两会话均须证明通过列授权后被 RLS 拒写。D.2 独立获批 writer 的 sentinel 通过仅是权限探针，产品验收必须走真实 protected BUY、Q21、到期 Job 和 O15，留存真实 Q17 更新、O44 先行回执及 Q15 CAS 后推。 [R4 原生验收](o16-runtime-plan-r4.md)

本次使用冻结计划、原 SQL 和既有实物 ACL 前像进行独立复核，仅落本报告。R1/R2/R3 的合成三臂首次运行、独立冷读、真实 COMMIT 后 ACK 丢失恢复及目录相容性仍属原生验收范围。
