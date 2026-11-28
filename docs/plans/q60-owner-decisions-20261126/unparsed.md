# 未建模控制语句（45 步）

v5 中任一成员含 `unparsed` 即入本组。45 条 selector 的 SQL SHA-256 及所在原资产 SHA-256 均按活动策略逐项读回比对。以下是原语句形态，DO 标签本身不证明其效果。

| 原语句 | 步数 | 对象或作用域 |
| --- | ---: | --- |
| `CREATE ROLE` | 13 | Brief/P09 注册及读取角色、FILL 配置发行及 BUY intent 写入角色、ledger incident owner |
| `DO $ack_owner$` | 1 | `a028:s0001`，`dayu_published_brief_ack_owner`。既有同名角色须有真实来源 |
| `DO $install$` | 22 | Outcome 终态、估值和配对守卫，BUY owner/claim/config/deployment，Brief 输入封存等。包括读前置断言与目录修改 |
| `DO $verify$` | 4 | `a086:s0032`、`a097:s0030`、`a113:s0030` 为 guard 前像原断言，`a132:s0001` 为 staged ledger incident 安装核验 |
| 其他 DO | 3 | `a102:s0008` 创建并启用七张原 P1 关系的触发器，`a114:s0018` 在两张 Q68 关系上更换触发器，`a108:s0001` 派生私有标量读取函数 |
| `SELECT` 断言 | 1 | `a087:s0004` 调用 Brief 外部门禁 profile 断言 |
| `CREATE EXTENSION` | 1 | `a100:s0003` 安装 `dayu_ineligible_identity` 中的 `uuid-ossp`，关联跨迁移 ACL 及外部前置 |

对象明细可用活动策略 `steps[].id` 联接，读取 `source_reference.source/selector` 的原文。另有 15 条同时标记 `reference_scope_unresolved`，其中两条还标记 `external_precondition`。结束语法识别后仍需关闭这些缺口和控制流副作用。现有 [control 白名单](../../../utils/q60_unparsed_control.py) 覆盖固定原件的子集，对目录手术、扩展授权、同名 ACK 角色收养分别有明确拒绝路径。[手术盘点](../../../utils/audit_q60_unparsed_surgery.py) 建模动态模板和预期差集，正式图绑定及全部运行期验收未核实。

| 方案 | 风险及对保护边界、ACL、原 writers、F0 的影响 |
| --- | --- |
| A．按 exact ID/SHA 逐条纳管，分别验证角色、只读断言、目录手术；扩展沿独立裁定 | 模板展开、目录绑定或角色归属可能误判。独立固定前像与后像，读操作验零目录变更，写操作逐项验允许差集。ACL、角色属性和成员关系逐项读回，原 writer、F0 守卫及目录前沿按共同约束保护。 |
| B．控制语句全部保持阻断，由原资产维护者提交独立、可核验的安装契约再重审 | 延迟正式闭包，拆分控制流时可能丢失原断言或原子性。待原像、ACL、原 writer 和 F0 边界证据齐备后，才能接纳新契约。 |

推荐 A。纯断言和受限角色可先证明，复杂目录手术继续等逐项证据。

**Owner 问题（是/否）**　是否允许按固定原件逐条纳管明确可证的安装动作，其余继续阻断？

裁定前可离线核对 selector 与原件摘要、列出每个 DO 的调用及副作用，分离只读断言、角色属性与目录差集，准备错前像、同名角色、错触发器及额外写入的拒绝用例。
