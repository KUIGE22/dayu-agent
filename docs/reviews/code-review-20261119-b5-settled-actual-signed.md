# B5 原生结算实付与签名恢复聚合复审

**PASS，开放 H/M/L `0/0/0`。** 接受提交 `25d609dfcb7034c5baaafeb0f0d5dde295c9bc84`，tree `0e1d9ddb334df316384dc130388d2885df28a61b`。基线 `b681fa673503fea2b3ca4be94f6cd3a22ed4d63e` 至接受提交的全 binary diff SHA-256 为 `10cf88a76c7d1b698de58ecada0906d600c0a8b6a94ee9c07d3f40db6116e4df`。只改 held 夹具和测试手册。独立重算两个提交 blob、现有文件及原生回执中的对应 SHA-256，三者一致，提交范围的 `git diff --check` 通过。

- 绑定方案独立复审 SHA-256 `92de88ecdfc25779a62835cf2d59cfbef5a9d20bc1d151158fab3822c6be9004`、独立代码复审 `c0e32c19d641c3d513f78b69dcbbb46eb065ae00aff4e0c266203ba2e78c6be6`、原生验证回执 `abdc5da62b52411f2721645afbbd6f8f14cd9946e39b9bf320ed0a641ca9df94`。独立核对回执中全部 18 个具名文件摘要。
- 独立收集和提交后的引用检查确认唯一 O10/O09 调用。固定 ARM64 PostgreSQL 16.14 正常入口运行 `test_o10_o09_buy_veto_population_replays_one_actual_commit`，1 条通过、0 条跳过，耗时 132.31 秒。同一合成 Q53/Q68/Q69 的原 O15 `SETTLED`、费用 `ACTUAL/MATCHED` 与原 `PAUSE_AND_INVESTIGATE` 简报复用。普通 bearer ACK 保留。签发与应用真实提交后各丢首响应，从不同后端用原声明或原操作键恢复。原应用只读事务核验独立签名 ACK 和三种决策。
- 运行前后容器、网络、卷、其他 Colima profile 和默认 Docker context 记录一致。独立核对本轮临时根、`colima-b5sig6` 客体与磁盘路径均已清除。初次删除客体后保留的专有磁盘已有单独删除记录。回执记录 0 个 host 挂载。

接受范围为隔离合成 PostgreSQL 中同一成功结算实付简报上的签名恢复。研究 CLI 的同场景共装、跨进程历史读取和正式部署仍有各自验收范围。
