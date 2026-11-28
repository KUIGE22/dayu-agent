# 跨迁移 ACL（5 步）

| v5 ID | 原 DCL 与作用域 | 缺口 |
| --- | --- | --- |
| `a108:s0003` | REVOKE ALL，`dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)` | 由受控 DO `a108:s0001` 派生，须证明来源及精确存在 |
| `a042:s0003` | REVOKE ALL，`dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)`，撤销主体另含 FILL publisher | 由 `a042:s0001` 派生，须证明来源及精确存在 |
| `a132:s0004` | GRANT EXECUTE，`dayu_ineligible_identity.uuid_generate_v5(uuid,text)`，授予 `dayu_staged_ledger_incident_owner` | 须证明扩展成员身份、版本及角色来源 |
| `a023:s0031` | REVOKE ALL ON ALL FUNCTIONS，`dayu_shadow_execution` | 授权点函数全集未封闭 |
| `a122:s0044` | REVOKE ALL ON ALL FUNCTIONS，`dayu_fill_control` | 授权点函数全集未封闭 |

历史 [ACL 解析报告](../q60-formal-20261125/acl-resolution-README.md) 的 2062/2062 为原 DCL 解析覆盖，当时有 25 条前置证明缺口。本组是当前 v5 仍带 `acl` 的五条。当前[正文图](../q60-formal-20261125/body-order-f0-provided-v1.json) 的 `acl_resolution_v2` 记录了其余步骤的创建/角色来源处理。五条中的三条同时有 `external_precondition`，仍计在本组。实时生效权限未核实。

| 方案 | 风险及对保护边界、ACL、原 writers、F0 的影响 |
| --- | --- |
| A．保留五条原 DCL，将真实创建者、角色与通配全集接入前驱图 | 目录缺对象或多出函数时仍阻断。用精确签名验证动态 helper 与扩展成员，通配执行前枚举并核目录全集，执行后核 ACL、grantor/grant option 和成员有效权限。原 writer 字节、可达权限和 F0 边界保持原约束。 |
| B．保留整体阻断，由原资产维护者另行签发逐对象 DCL 版本供审查 | 展开时可能遗漏重载、grant option 或角色继承，导致过授、漏撤或影响原 writer。须证明新 DCL 与原动作在同一点逐对象等价，保留 F0、有效 ACL 和原调用面，单独签发后才可用。 |

推荐 A，以原 DCL 为权限真源。由策略和目录证据决定是否能执行。

**Owner 问题（是/否）**　是否保持五条原 DCL，待逐签名及通配全集的创建和顺序证据闭合后再纳入正式图？

裁定前可从 `install-order-acl-resolution-v1.json` 的 `entries` 提取原 DCL、角色、签名和来源，建立通配候选对象表与变化点，准备缺角色、错重载、漏撤和额外 grant 的验收用例。
