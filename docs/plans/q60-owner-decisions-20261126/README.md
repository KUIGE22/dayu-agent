# Q60 正式安装阻断项裁定包

| 组 | v5 步数 | 需要 owner 裁定 | 一句话问题 |
| --- | ---: | --- | --- |
| [未建模控制语句](unparsed.md) | 45 | 是 | 是否允许按固定原件逐条纳管明确可证的安装动作，其余继续阻断？ |
| [实现冲突](implementation-conflicts.md) | 12 | 是 | 对尚未选定的四组，是否采用「原基线优先，后继逐组单独签发」的选择规则？ |
| [生成产物](generated.md) | 13 | 是 | 正式安装应采用经双重核验的预生成 SQL，还是在安装端运行固定生成器？ |
| [扩展](extension.md) | 4 | 是 | 是否由部署方先交付经精确验真的扩展前置，Q60 只验收该前置？ |
| [跨迁移 ACL](cross-migration-acl.md) | 5 | 是 | 是否保持五条原 DCL，待逐签名及通配全集的创建和顺序证据闭合后再纳入正式图？ |
| [其余直接阻断](remaining-blockers.md) | 39 | 是 | 对确认缺少提供方的对象，是否以显式外部前置为默认，仅经单独签发才转入 Q60 正式闭包？ |
| 合计 | 118 | 6 个问题 | |

## 核数与证据边界

按 [v5 报告](../q60-formal-20261125/dependency-closed-run-v5.json) 的 `blocked` 逐执行单元统计，每条均为单成员、`static_unresolved`、`not_run`。对每条取 `static_issues[*].issues` 并集，按 `unparsed`、`implementation_conflict`、`generated`、`extension`、`acl` 五标签归组。五个集合两两互斥，共 79 条，与任务给定数字一致。余集 39 条实际构成为 25 条纯外部前置、11 条纯引用范围未闭合、3 条延期查找目标不可用。7 条 `replacement` 全在实现冲突组，唯一直接阻断的 `barrier:p1-complete` 在扩展组。

用当前[正文图](../q60-formal-20261125/body-order-f0-provided-v1.json)和[活动策略](../q60-formal-20261125/install-order-f0-provided-v1.json)，按 [闭包判定](../../../utils/q60_dependency_closure.py) 离线复算，118 条 `blocked` 与 559 条 `tainted` 的记录逐条与 v5 一致。当前正文图 SHA-256 为 `c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680`，v5 记录为 `1fe6416b59d392ec6e6ff555f9db009646bc0efb61b55cfee1b846a85ac1bcf8`。产生差异的变更及历史正文图字节未核实。计数和既有运行结果以 v5 报告为准。该报告 SHA-256 为 `5ec10de3bf14d1a9aa8d3dffbbea84ce504d00f9ed40da1e82ea3c02ef61cbef`。

v5 记录首个运行失败为 `a015:p2533` 的 `Q60_INDEX_SOURCE_UNSUPPORTED`，首错后 3693 条未尝试。这两类和 559 条传递受阻均在 118 条之外。[v6 静态预扫](../q60-formal-20261125/prescan-v6-README.md) 中另列的 `CREATE SCHEMA` 验后权限问题也在本表范围之外。

各方案共同保留原迁移锁、真实 F0/0010/I 与 M3 准入、单根事务及失败整根回滚、禁止未申报目录变更、原 writer 字节和权限边界。签发后仍需实库核对对象、ACL、原目录及原 writer 不变量。本次实库状态未核实，v5 标记 `installable=false`、`live_acl_verified=false`。
