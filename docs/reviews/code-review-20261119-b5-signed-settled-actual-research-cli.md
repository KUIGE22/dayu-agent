# B5 同库研究安装、结算实付与签名恢复聚合复审

**PASS，开放 H/M/L `0/0/0`。** 已接受的测试提交 `47955f412b6f275940ccb1d5725d28d700cdd1bb`，tree `e665d367f258c2ecad4da3930d321f276896d5a2`，直接父提交 `5952226fb7c24b7a116be31228c6d7a58618a852`。完整 binary diff SHA-256 `0b91388f1ee07759288db7ddd93bc349b72a2b36e055ca221a054b9941a218f8`，仅修改两项批准的测试 Python 文件与 `tests/README.md`，`git diff --check` 通过。正式验证回执 SHA-256 `7bd158b402958d30cab22cc5b4b3958b47adcff9daefeaf924f8fe8a4e5e9cb0`。已逐项核对回执内 48 个具名文件、29 个工作树文件与 Git blob、冻结候选运行前后清单、原计划与两次修订的来源摘要。

- 隔离 Linux ARM64 PostgreSQL 16.14 共 5 项通过、零跳过。新增精确节点 `test_o10_o09_signed_settled_actual_after_research_cli` 为 `1 passed in 134.19s`。原 O10 成本与签名节点、O11 双 VETO 节点、真实研究 CLI 双成本节点及原 F0/B5 同库 bridge 节点共 `4 passed in 1128.08s`。逐项对照批准计划中的节点、收集输出、命令输入及两组退出码。Ruff 和 Pyright 通过，Pyright 零错误。
- 新节点以实际研究 CLI 安装同一个独占物理数据库。专用管理连接、受限应用和最终重建的只读连接使用同一数据库名、OID 和 PostgreSQL 版本，实际 backend 区分。原生产路径完成受限应用 O15 的真实 `SETTLED`，维持 O44 回执先于 Q15 CAS。真实费用截点为 `ACTUAL/MATCHED` 并匹配实际账单。评估范围内各有唯一 Q53/Q68/Q69，同一简报上精确匹配原 Q60 普通 ACK、直接会话 ACK、HMAC ACK 及三项 HMAC 决策。签发与应用操作各自通过真实提交后丢确认的恢复路径，原凭据与完整目标键仍由既有辅助核验。最终在新的 `REPEATABLE READ READ ONLY` 事务读取已发布 Q69 原字节，复算内嵌 P09 恢复证据摘要并与同库原 O15 事件、Q53/Q68 和唯一终态历史对齐。
- 首次运行揭示原测试将已接受的 O44 后继安装误判为例程正文漂移。r2 只修正测试断言，独立固定归档与后继两段正文，核对完整定义外壳以及两阶段严格相同的 owner、SECURITY DEFINER 和执行权限，并逐字比对其余四个原函数。第二次运行确认原业务断言完成至六项动作，但最终附加核对间接执行 `SELECT FOR SHARE`，被只读事务拒绝。r3 只替换该附加断言，使用已发布恢复证据。既有 O42 发布前复算仍原样执行。两次失败日志与独立清理记录保留，最终冻结候选五项全部通过。
- 正式运行无宿主挂载，已核验专用数据库镜像、原 P1 与 original395 归档前后摘要。容器、网络、数据卷、其他 profile 与默认 Docker context 的前后记录一致。已只读实查隔离 `b5src6` profile、Lima 实例、附加磁盘、专属 Docker context 及三个尝试各自的宿主临时根均已不存在。

验收范围为单一隔离 PostgreSQL 数据库中的合成研究安装、真实原结算、实付与签名恢复。生产写入与生产 SQL 沿用原有实现。
