# Host Store V3 三段 ADMIN 代码审查

未发现实质性问题。**PASS，开放 H/M/L 为 0/0/0。** 源码观察阶段记录的 ADMIN-C1（中）和 ADMIN-C2（低）均已关闭。本次审查于 2026-11-21 18:41 +0800 复核冻结候选。

## 审查对象

- 原基线 `eeb9bac57eb6ea384d61c3211752f0072988454b`，计划提交 `4fddc91867cebb59d393bb010fb59a17893e73ea`。接受的 R1 计划 SHA-256 为 `e603adfc5c3dae220ca8b6c1b61a888b033173bea8b33cda40bf10cf47c47e77`。
- 四文件补丁按 `git diff --binary HEAD` 后紧接新测试的 `git diff --no-index --binary -- /dev/null tests/application/test_host_store_v3_admin_transforms.py` 字节计算，SHA-256 为 `77070278b10400c4375fe641514ec3d4941082650cea689742f09231cad1163f`。
- 接受范围为合成 `CURRENT_FIVE` 旧库在私有父状态中的三段 ADMIN，以及同一物理库的 genesis OPEN 冷恢复。

| 冻结文件 | SHA-256 |
| --- | --- |
| `dayu/host/host_store_v3_operation_contracts.py` | `84b307e0fc03c42595a3a3cc1dd7e5a5181e2a2f9760e402a308e1c23a4441f5` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `7ccf5ca5a333121ae657a7b95d90acc8df556d9375957a4c9dcf765a37352817` |
| `tests/application/test_host_store_v3_admin_transforms.py` | `78161c541acd1fed3f2a754d277e635d78d17963b029fc805c484ec7f964b0c8` |
| `tests/README.md` | `36b2d790ead9eb5efc5072abd2421415c8d35be4bea136c4d79802a7d4bcbd75` |

## 复核证据

- 同一私有父端在 `issue` 校验持有线程、原连接对象和相邻序号，从实际只读检查取前缀。`execute` 比对原 capability 实例和完整请求字节，随后重新持锁并复核实际前缀。缓存按原父、连接、记录实例及请求字节命中，UNKNOWN 和 INVALIDATED 在查缓存前均拒绝。旧 INIT 经真实提交及冷回读仍返回原 130 字节请求对应的 320 字节结果。参见 handler 6457–6569、6640–6699 行及独立重跑的三项原 INIT 测试。
- 每段转换从 C 的不可变备份和 manifest 核前驱。JSON 覆盖持久完整 15 列的业务根，只对 `resume_source_json` 执行原值 CAS。FULL/FK 的单个 `BEGIN IMMEDIATE` 同时写 A0 和 W19，按实际行、整条回执和 W19 复验后才实际 COMMIT。present/no-match 依旧提交回执及 W19。Bitmap 0→1→3 各自绑定当前定义元组及原静态 M。参见 handler 5729–5897、5996–6138、6570–6638 行。
- 真实 COMMIT 失败及真实 COMMIT 后独立读回异常都使原父进入 UNKNOWN。新父从同一文件冷验已提交前缀，允许推进尚未提交阶段。已结算后应答丢失由同父缓存吸收。历史阶段 3 内的阶段 2 报告按其原请求和物理 A0 重建。跨新连接生成的报告仅供新阶段使用。真实 authorizer 拒绝、提交后观察失败和协调重封历史 key14 的原生测试覆盖三类路径。参见新测试 328–441、652–693 行。
- ADMIN-C1 的修复将同一快照的实际 W19、完整物理 OPEN A0 序列和实测计数交给原 `verify_writer_boot_lineage`。相干重封的 UTC 倒退及 A→B→A boot 链分别命中原时钟和身份拒绝。INIT 原单调值只在仍可从持久 W19 独立读取的 epoch 1 使用，后续折叠来自实际回执。参见 handler 6139–6219 行和新测试 603–649 行。
- ADMIN-C2 的修复把实际收到的字节交给旧 INIT admit 和 reserve，父端期望字节独立传入。初始实现已有外层逐字比对。最终错请求、真实 INIT、冷验及 ACK 结果回归均通过。参见 handler 6517–6569、6664–6679 行。
- 审查者实际运行新目标 30 项及旧 INIT 请求、结果、前后根黄金向量，实际提交后新连接只读，以及 ACK 原结果回读，共 **33 passed，2.16 秒**。另读取并核对实施方九文件回归日志及 JUnit XML，**384 passed，1 skipped，35.18 秒**。跳过项要求 Linux 原生 SCM_RIGHTS/CLOEXEC，本次平台为 Darwin。实施记录列明 Pyright 0/0/0、Ruff 与 diff check 通过。

## Open Questions

无。

## Residual Risk

- `ABSENT_NO_TRANSACTION` 仍需实际源缺表分支及对应的独立冷恢复验收。当前试验中移除预期表会被拒绝。
- SEALED 及更长前缀冷恢复、完整 44 项处理器正文与测量、安装后静态 M、正式 A1/A2 和 ACTIVE 进程准入由各自 owner 后续验收。此处签收的是上述 SQLite 组件。
