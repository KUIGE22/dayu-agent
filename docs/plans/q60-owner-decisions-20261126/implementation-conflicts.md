# 实现冲突（12 步）

| 同签名对象组 | v5 阻断 ID | 需核的差异 |
| --- | --- | --- |
| Bounded Brief guard | `a083:s0012`、`a086:s0033`、`a097:s0031`、`a113:s0031` | 从 bounded 增至 eligible、threshold、P09 路由，涉及已有触发器和 pairing guard |
| O44 economic planner | `a000:s1860`、`a025:s0001` | seed 从 text/UTF8 路径转为 bytea，新增拒绝 NULL kind |
| O44 projection append | `a000:s1863`、`a025:s0004` | 重放保留锁定头、回溯 genesis 并加 LOT/RESERVATION 锚校验，原 INSERT 尾段相同，整函数正文有变化 |
| Retained nested checker | `a000:s1436`、`a006:s0007` | 增加 threshold-policy schema 与 checker，原件预期目录除正文摘要外等价，实库等价未核实 |
| Execute request | `a021:s0001`、`a119:s0006` | 内联 claim 鉴权移至私有 helper，须保留 Job/attempt/lease/token、鲜活授权和 producer 私有权限 |

同签名原件有不同实现，五个基线锚点和七个 `replacement` 均在 v5 直接阻断。完整签名、原件 selector、ABI 和正文差异见[实现冲突 v1](../q60-formal-20261125/implementation-conflicts-README.md)。六个 sealed view 的旧 replacement 误标在 v1 文档另有说明，未进入上述 12 条。

[实现冲突 v2](../q60-formal-20261125/implementation-conflicts-v2-README.md) 已条件指定 guard 链，v2 文件另列 8 条未选实现和 4 条条件 guard。此链仍须保留 `a083:s0012 → a086:s0032 → a086:s0033 → a097:s0030 → a097:s0031 → a113:s0030 → a113:s0031`，逐步执行完整原 DO、严格紧邻前像和相同 ABI 验证。三个 DO 计在未建模控制语句组。正式图接通与实库验收未核实。

| 方案 | 风险及对保护边界、ACL、原 writers、F0 的影响 |
| --- | --- |
| A．四组按原基线优先准备，后继按组单独签发 | 依赖后继的功能会继续阻断。对已有基线候选逐个证实调用闭包，retained 若无可证基线则继续阻断。保持原 writer、原 ACL 及 F0；受控后继只有通过精确目录/权限差集和行为验收才进入新图。 |
| B．四组一并提交完整后继组合供 owner 选版 | 组合内可能出现重放、lease、schema 作用域或 callers 不兼容。逐签名证明 before/after、绑定、owner/ACL、触发器及全部依赖，同时证明原 writers 和 F0 不变量。整套证明齐备前继续阻断。 |

推荐 A，先用原基线做候选，再用最小闭包单独说明每个后继的必要性。guard 的既有条件裁定沿原条件执行。

**Owner 问题（是/否）**　对尚未选定的四组，是否采用「原基线优先，后继逐组单独签发」的选择规则？

裁定前可以对照冻结 ABI、正文、调用者及权限，准备跳链、既有 OID/触发器错绑、账本重放不一致、lease/授权丢失的验收向量。
