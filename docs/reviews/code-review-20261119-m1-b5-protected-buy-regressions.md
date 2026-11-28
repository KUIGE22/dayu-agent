# M1/B5 受保护 BUY 兼容回归与 Worker 计划基线复核

**PASS，开放 H/M/L `0/0/0`。** 已接受源码提交 `86b03e13fa2d0350c7674febd579a6e9f254fa55`，tree `d1c1c53a9baf1ab5a62e528f8c13c6a2fd8c1d36`，直接父提交 `bbac139192980286e77a81ec08a87d4d675c02ce`。完整 binary diff SHA-256 `8cfe8ac9ea758fdff4fd5d04c6dd05875753ed130d066588cb545231688eb5ec`，仅修改两个批准的测试文件，提交范围 `git diff --check` 通过。

- 正式验证回执 SHA-256 `46c705da4499ea9062ecaaf9aa0ce34ece5572b8497d1f2fec5409c80eb86c0b`。独立核对 54 个回执文件、12 个候选文件及对应提交 blob、各组运行前后清单、M1 归档 `539d23859a21ce81830e10dec0e37e8c5ce8dd43` 与 tree `16d480a79d44d0adf27cc2b3f64aaf7104cd7450`、164 个冻结 M1 依赖文件。宿主 Ruff 和 Pyright 通过，收集恰好 3 个节点。
- 隔离 PostgreSQL 16.14 的三个合成场景各自使用专用数据库。原 M1 受保护 BUY `316.87s`、旧 O08 受保护 BUY `309.66s`、公开研究 Worker 的 `valid-assessment` `8.31s`，各 1 项通过且零跳过。原 M1 场景通过真实迁移、捕获及首条 Q12 对已封存 Q07 的引用，再通过受保护 BUY、两臂 VETO、结算与人工回执。它沿用旧测试辅助投影研究评估。公开 Worker 在另一独占数据库中验证真实公开启动和已校验评估。M1 封存证据驱动公开 Worker 并延续至实付和签名的联合场景属于下一计划。
- 两次先前失败均为测试夹具边界，并保留精确退出码、失败日志和清理记录。签名修复让已装配替身接收原调用转发的 `research_installed=False`，并继续核实原管理引擎。目录修复把冻结签名会话 SQL 中给 `dayu_synthetic_brief_session_owner` 的既有授权入口 EXECUTE 纳入精确白名单。原 SQL、例程主体及权限写入沿用现有来源。
- 正式运行无宿主挂载，数据库原始归档的运行前后核验一致。容器、网络、数据卷、其他 profile 与默认 Docker context 的前后记录一致。已实时核对隔离 `b5m16` profile、Lima 实例、附加磁盘、专属 Docker context 及三个尝试各自的宿主临时根全部不存在。

## Worker 计划基线复核

精确计划 SHA-256 `3aadb1bc618efcb974464ea26559a744dd08b57439b865a3211f209283cc2c55` 已独立绑定至本报告所列 `86b03e13fa2d0350c7674febd579a6e9f254fa55`。逐项验证计划的 33 项文件摘要同时匹配被接受的 Git blob 和当前文件。允许随后直接子提交仅新增本复审报告。用于新隔离实施工作树之前，核唯一父关系、唯一追加路径、报告 SHA-256、全部 33 项摘要及 `bbac139` 到已接受源码提交的完整补丁。记录新 HEAD/tree 后沿用原计划。其它源码变化须再复核。
