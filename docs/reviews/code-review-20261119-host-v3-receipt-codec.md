# Host V3 A0 代码与验收独立复审

**PASS。开放 H/M/L 0/0/0。** 本轮验收到操作回执的规范字节、物理投影与索引成员计量，以及保持 `NOT_ACTIVATED` 的 P0 包兼容性。中心 writer、ADMIN 激活、NO_IO 原生写入、常规 Host 发送和恢复待后续验收。 [冻结计划](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/plan.md>) [计划独立复审](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/plan-review.md>)

## 冻结对象

| 对象 | 值 |
| --- | --- |
| 基线 HEAD | `0eb9e2cfa2dde2d3a82ed03afd528c90747e4626` |
| 候选 Git tree | `acd1032bb9b2c21e8b249418fba78f02bacabb16` |
| A0 计划 SHA-256 | `abe60f019c4c12e6d5cdc4cb1a334b6c1e282eb8bb22546dfb726d685f9f4cb4` |
| 七文件摘要清单 SHA-256 | `a565c433c8f931de66e518880fa70cba48664ec9599a9afe065d293479e960da` |
| 二进制 diff SHA-256 | `7682b7c84186f3eaa569c6fc56750321681b18bd9020e75bcf8a712b8734a89e` |
| 验收回执 SHA-256 | `7c05bf00e872e9cf6d960170d5d1b7f719f86af4f32435dff4aba69ee5035018` |

独立重算七个文件，核对工作树、隔离 index、Git tree 和 `--binary --full-index` 补丁。隔离 index 的 `git diff --check` 无错误。原计划的五文件及获批准的两个包回归测试为完整差异范围。 [七文件清单](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a0-final-files.sha256>) [精确补丁](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a0-final.patch>) [Git 状态](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a0-final-status.txt>)

## 代码与覆盖

- **M1 已关闭。** FAIL_RECOVERABLE 和 REPAIR_RESUME 均接受失败时的 `COMPLETE` 阶段，保持与原 SQLite 约束一致。独立内存复核两条带原 BEGIN 的规范回执和状态索引。**M2 已关闭。** ARCHIVE 字段的精确版本为 1，独立变体的版本 2 在 Body 校验拒绝。 [首轮发现](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/code-review-f23ae59c.md>) [固定版本](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:108>) [失败阶段](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:307>) [回归](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/application/test_host_store_v3_receipt_archive.py:496>)
- 独立比对原设计 103 个 Body 键与 SQLite DDL 106 个物理列。52 份独立向量的 Body 哈希与嵌套 wrapper 逐字节一致，51 份有效形状回读与适用索引映射匹配，字段下界诊断按预期由生产解析器拒绝。独立在内存验证 exact scalar 子类、CBOR 键顺序和真实 UTF-8 字节错误，以及缺 BEGIN、错误类型、错误阶段和原 BEGIN 六字段错配。原生 SQLite 测试以冻结 DDL 回读已定义的合成回执，事务回滚后 receipt 数和 writer epoch 均为零。 [物理回读](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/dayu/packaging/host_store_v3/receipt_archive.py:1026>) [原生逐行回读](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/application/test_host_store_v3_receipt_archive.py:293>) [独立向量](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/fixtures/host_store_v3/operation_receipt_schema_v1.json>)
- 补充测试按两个明确的源根绑定文件集合，历史根要求原三文件，本轮源码根要求加上 `receipt_archive.py`。临时 wheel 和安装后逐文件核对字节及目录，原启动入口、空 package init、不可访问资源的检查及 P0 stub 的封闭调用图继续成立。实测五阶段各退出 0，安装后的 console 回报 `NOT_ACTIVATED`，本轮 venv 和 wheel 归属目录已清理。 [P0 入口与纯模块检查](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/packaging/test_host_store_v3_runtime_broker.py:385>) [源码根检查](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/packaging/test_host_store_v3_package_distribution.py:1018>) [wheel 与安装读回](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119/tests/packaging/test_host_store_v3_package_distribution.py:643>) [真实五阶段日志](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a0-wheel-smoke.log>)

定向套件 43 项通过，回执模块在分支模式下的覆盖报告为 98%。兼容套件 461 项通过。当前文件系统无法创建只差大小写的路径，相关用例跳过 1 项。真实五阶段 wheel smoke 从兼容套件单独选出运行并通过。Ruff 通过，Pyright 0 错误。 [定向覆盖](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/focused-controller.log>) [兼容套件](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/compatibility-final.log>) [Ruff](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/ruff-final.log>) [Pyright](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/pyright-final.log>) [控制者验收回执](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/host-runtime-slot.9pzgYR/a0-validation-receipt.json>)
