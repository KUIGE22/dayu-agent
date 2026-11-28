# 生成产物（13 步）

`generated:00` 至 `generated:10` 为 `dayu_shadow_execution._admission_pre_e_native_v5` 的 11 个复合行类型重载，覆盖 allocation、policy、risk、cash、portfolio、lot、projection receipt、reservation、proposal line、proposal、treatment。`generated:11` 和 `generated:12` 为 `_buy_fill_key_native_v1` 的 request 与 order 重载。完整身份和两份 JSON 规格的精确 selector 见 [生成清单](../q60-formal-20261125/generated-selectors-v1.json) 的 `units[]`。

每单元含 CREATE FUNCTION、ALTER OWNER、REVOKE 三个固定动作，共 39 条。 [生成校验](../../../utils/q60_generated_selectors.py) 核固定生成器、源规格、selector 和产物摘要，标记运行绑定未核实。活动策略仍标 `generated`。正式安装需要确定发布方式，并证明复合行字段顺序、OID、类型、nullable 及函数特性与原契约相符，owner 与 REVOKE 也得到验后。

| 方案 | 风险及对保护边界、ACL、原 writers、F0 的影响 |
| --- | --- |
| A．发布预生成 SQL，独立重放复算并双向核对规格与产物 | 发布物可能与生成器不同步。固定规格、生成器、完整 bundle 及各动作摘要，漂移即拒绝。三动作同根完成并精确核 ACL，安装前核原 F0 依赖，保留原 writer 及其编码语义。 |
| B．安装端运行固定生成器，在执行前比对封存输出 | 安装器新增生成环境与输入解析的信任面，依赖/默认值漂移可能改变 canonical bytes。必须确定性重放并与签发动作逐条一致，保持同一 ACL 验后、原 writer 和 F0 证据。 |

推荐 A，产物可独立审查，安装端可在运行 SQL 前直接验证签发的字节。

**Owner 问题（二选一）**　正式安装应采用经双重核验的预生成 SQL，还是在安装端运行固定生成器？

裁定前可整理已有规格、摘要、签名及 owner/REVOKE 清单，设计字段换位、NULL 默认分歧、动作缺失与 hash 漂移的拒绝用例，准备可重放的发布验收说明。
