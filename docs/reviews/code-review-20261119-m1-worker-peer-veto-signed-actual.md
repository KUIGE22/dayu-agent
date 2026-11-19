# M1 工作器双臂 VETO、实付与签名恢复聚合复审

**PASS，开放 H/M/L `0/0/0`。** 已接受源码提交 `69a796267d464bbca256f03ff02154bb160b2944`，tree `0c9d2b2ef0402b1c39942dff5e259a4c43bfece8`，直接父提交 `81ad2173bac7b35bcd2c15542e7fb9e0e3508bfc`。完整 binary diff SHA-256 `f59f2873787ebc0525c25df636572b1600a45db9f449155733d27a6ebdbdc5c0`，仅修改批准的三个测试 Python 文件和测试说明，`git diff --check` 通过。

- 批准计划 SHA-256 `3aadb1bc618efcb974464ea26559a744dd08b57439b865a3211f209283cc2c55`，正式验证回执 `c12843ee9515f55ca9d2408f3837cc61f37fe55048ca763f268564093efb10d3`，兼容回归回执 `46c705da4499ea9062ecaaf9aa0ce34ece5572b8497d1f2fec5409c80eb86c0b`。独立核对 60 个回执具名文件、36 个候选文件与提交 blob、33 项计划基线摘要、各组运行前后清单及 164 个固定 M1 依赖文件。实际 M1 归档 HEAD `539d23859a21ce81830e10dec0e37e8c5ce8dd43`、tree `16d480a79d44d0adf27cc2b3f64aaf7104cd7450`，工作树干净。
- 隔离 Linux ARM64 PostgreSQL 16.14 的四个精确节点各 1 项通过，共 4 通过、零跳过。新增 `test_native_m1_research_worker_drives_peer_veto_and_signed_actual` 为 `312.19s`，原 M1 为 `309.26s`，旧 O08 为 `304.94s`，独立公开 Worker `valid-assessment` 为 `8.34s`。已核对每组节点、收集与实际日志和零退出码。Ruff 与 Pyright 通过，Pyright 零错误。
- 新节点在同一个独占物理数据库中验证真实 M1 迁移和捕获。首条 Q12 引用同证券的完整已封存 Q07。Q0 的原 ADMISSION 和 FILL 在评估表仍为空时已提交，后来走原 O15 达到 `SETTLED`。公开研究 Worker 针对同一原 Job 和 C1 首次原生投影 Q31，并提交 `VALIDATED / USABLE` 的 REJECT、Q34/Q37/Q39 和完整的非空 Q38 引用。精确匹配回执、实际调用键、原载荷摘要及已封存 Q07/Q08 项。替换引用摘要被原解析拒绝。应用角色与受限 SYSTEM 各自核对已有写入口的拒绝行为，成功回执与原 Q39 保持唯一。
- 两条 VETO 使用同一个 Worker Q39 和原计算器，把各臂目标从 12 降到当前持仓 10。原 O28 留存零增量终态，不新增账本交易、订单量或预约。新物理连接在同库名、OID 和服务版本的 `REPEATABLE READ READ ONLY` 事务复核父链、旧资金和 LOT 前像、同一 Q31 从 `ESTIMATE/PENDING` 到 `ACTUAL/MATCHED` 的已封存费用截点，以及同一评估的 Q53/Q68/Q69。沿原写入和恢复辅助验证普通应用 ACK、HMAC 签发与应用的提交后恢复及三项签名决定。已发布 Q69 的恢复正文摘要再次匹配原 O15 终态。M1 源物理版本和目录断言保持成立。
- 正式运行无宿主挂载。已核对固定 PostgreSQL 镜像和原生归档摘要，容器、网络、数据卷、其他 profile 和默认 Docker context 的前后记录一致。已实时确认专用 `m1wr6` profile、Lima 实例、附加磁盘、Docker context 和主机临时目录均已清除。

本次验收使用合成 C1 模型结果、行情和账单。Q40–Q42 由原测试夹具投影，实际 O28、O15、计费和签名写入沿既有入口执行。部署、真实资金与真实模型服务在本次验收范围之外。
