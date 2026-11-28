# Host Store V3 A2.0 可见性计划独立复审

**PASS，开放 H/M/L 0/0/0。** 精确计划 SHA-256 `7a8f072aa4e386c821f5845c84afcd2d9d8438f0e7a741af4059537045e7fc78`。入口和出口均核对隔离分支 `codex/primary-host-v3-runtime-slot-20261119`、干净 HEAD `32fed220c5f0e648d3bc9d856e0ca023cc5b39fa`、tree `0bc286500117dc1daff35fac9d87551e970d94f2` 以及计划中的四个源码与测试摘要。并行代码合入后，按计划重新绑定基线再实施。 [冻结计划](plan-20261119-host-v3-run-visibility.md)

- 保留现有即时 `run_outcome_escrows→runs` 外键和五个新增关系。三态来源字段让普通 RUN 读取保持 `runs` 单表和原 19 字段，也保留了已发布 outcome 在 escrow 清理后的来源区分。之前 A0 的普通读取 JOIN 选择由本方案明确取代。公开过滤与内部 20 字段根在 A2.1 单独冻结。 [设计对照](</Users/wsk/Documents/ChatGPT/投资agent/docs/quant-agent-shadow-trading-design.md:1240>) [原生决议证据](decision-evidence-20261119.md)
- 独立从精确计划提取两段 SQL，进程内替换已冻 DDL、COPY 和校验摘要常量，通过原 SQLite staging、legacy backup、五表交换、提交及新连接读回。SQLite 3.50.4 在 fresh、原 current-five 和原 pre-run-cancel 规范化路径得到同一个 59 行目录，SHA-256 为 `c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750`。实际验证末列 cid19、原外键和普通短/长 ID 的 CREATED 行原值保留，新列为 ORDINARY。合成工作目录已删除。 [独立原生结果](independent-a2-catalog-rebuild.json) [复现脚本](independent-a2-catalog-rebuild.py)
- 原旧 V3 反例真实目录 `da0047…`、user_version 3。新目录/种子检查、升级读回和 A1.3 SCHEMA_VERIFY 在只读连接拒绝，文件字节不变。合法旧 user_version 0 仍沿原识别与预检路径，正式实现不得接纳旧 V3 摘要或修改旧库入口。
- 新 INSERT/UPDATE 触发器只约束本地来源形状和原 escrow 存在状态。正式认证、真 PG CONSUMED、容量与原回执同事务，以及丢 ACK 的真实多进程恢复继续依赖 A2.2/A2.3 执行验收。原有 prototype 的相应证据明确是合成 SQLite，不能提前宣称这些依赖已闭合。A2.0 验收仍须覆盖计划中新增 seed guard 和具体触发器拒绝、无半成品与完整相邻回归。 [已有原生原子性探针](a2-native-visibility.json)

当前资格仅限进入 A2.0 源码实施和验证。工作树未修改。
