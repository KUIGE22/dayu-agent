# A2.0 RUN 可见性暂存独立代码复审

2026-11-20 · **PASS · open H/M/L 0/0/0**

| 核对项 | 冻结值 |
| --- | --- |
| 源工作树 | `Primary-Host-V3-Run-Visibility-worktree-20261120` |
| 基线 commit | `bf3a5bc714cf298b35c0bd05d86bd08340f1b453` |
| 基线 tree | `ee95c4e36b0784119dd3e7b4ef0212d9c3cd77bf` |
| 计划 SHA-256 | `7a8f072aa4e386c821f5845c84afcd2d9d8438f0e7a741af4059537045e7fc78` |
| 代码候选 tree | `5e5625e994eb66c2f7735661fffcb513a9f7dc90` |
| 二进制补丁 SHA-256 | `7a6cc5213d3ca633a6a65c34c4dbb4d03609a646b84775ac966266460a961a2c` |
| 七文件 SHA-256 清单的 SHA-256 | `b8b620f637082ee46acb95818652d8a70264a211da66012a31e3353940cbf5c7` |

从隔离工作树复算补丁并逐项验七个文件 SHA-256。候选只涉及两处生产文件、三处应用测试和两个 README。核对候选 index 的树身份及 `git diff --check`。

- `runs` 原十九列后追加第 20 列 `run_visibility`。新列 `TEXT NOT NULL DEFAULT 'ORDINARY'` 的枚举和 `state/row_version` 检查与计划字面 SQL 一致。原 FK、索引和旧库目录定义保持原身份。
- 触发器拒绝直接写入 `OUTCOME_VISIBLE`。仅允许同一 `run_id` 从 `PREPARATION / created / v0` 变为 `OUTCOME_VISIBLE / running / v1`，前提是实际 escrow 为 `COLLECTING`。合成原生用例验证缺父 FK、稳定触发器错误、错版本和换键拒绝、读者快照及事务回滚。
- 两种真实旧 0 目录经原入口重建。复制逐行保留五表原列、值及存储类，并显式写入 `ORDINARY`。保留原备份、交换前后新字段核验与提交后独立连接恢复。复制注入合法隐藏种子会在首次换表前拒绝。
- 实际 SQLite 3.50.4 重放控制者探针，输出与独立目录重建探针相同。新空库及两路原生重建均得到 59 条和 `c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750`。真实 57 条的旧 `da0047f565e8daa3906af65ed78120ec39e7ca7bb0e31385e901ec0ea42988d1` 在新入口拒绝，库文件字节保持一致。新库中孤立隐藏父只有 schema-only 读取可通过，epoch 0 seed 拒绝。
- 三个精确测试文件独立运行 `106 passed`，结束时重算补丁身份相同。FK 漂移用例只替换 escrow 的外键动作，并直接确认 provider FK 为原 `RESTRICT`。触发器、默认值和 FK 变体均由实际 schema handler 返回 `SCHEMA_DRIFT`。

作者原生日志 `ed1ec83717522b90c4a51f8649c24f4a2f145f67612a982e8ff87addeff0a43d` 记录 514 通过、1 跳过、1 项主树 wheel 用例未选。Ruff 和 Pyright 日志均通过。由覆盖率原数据复算改动源码合计分支覆盖率 42/50（84.00%）。`host_store_schema.py` 的分支为 22/24，`host_store_legacy_rebuild.py` 为 20/26。后者漏测分支属于原有路径。

复审结论适用于 A2.0 合成 SQLite 暂存和原历史重建。公共 RUN 读取、专用写 owner、跨 PostgreSQL 发布和实际包安装属于后续验收。

[精确七文件清单](a20-final-files.sha256) · [精确补丁](a20-final.patch) · [源码原生重放](a20-controller-native-catalog-rebuild.json) · [作者测试日志](a20-author-native.log)
