# Host Store V3 三段 ADMIN 实现与验证

基线 `eeb9bac57eb6ea384d61c3211752f0072988454b`，实施前 HEAD `4fddc91867cebb59d393bb010fb59a17893e73ea`。采用 [R1 方案](plan-20261121-host-v3-admin-transforms-r1.md)，SHA-256 `e603adfc5c3dae220ca8b6c1b61a888b033173bea8b33cda40bf10cf47c47e77`。以下结果来自隔离的合成 CURRENT_FIVE 旧库。

## 实现

- 同一私有父状态按序签发三个阶段的现场能力，保留原 ordinal1 的 130/320 字节合同。第二、三段各使用原实际写根，按完整 15 列计算前后业务根，以原值 CAS 更新 `resume_source_json`，提交原 A0 106 列及 W19。实测位图依次为 0、1、3，定义元组指向对应阶段的实际回执。
- 从同一物理目标的新只读连接核验原 C、完整首段前缀、原业务结果和 writer。重新连接先返回原 320 字节初始化结果，再逐级验证已有转换。旧 stage3 中保留的 stage2 报告按其原请求重建，新连接生成的报告只用于该连接后续请求。
- 实际 SQLite COMMIT 被拒或已成功但结算前故障时，原父进入 UNKNOWN。新父先核当前持久前缀，只执行尚未提交的一段。结算后的回复丢失从同连接缓存返回原字节。
- C1 已处理。冷读使用原 writer boot/UTC 验证器和实测段计数。相干重封 A0、TX、W19 的实际测试分别拒绝 UTC 倒退和退役 boot 重入。C2 已处理。原 ordinal1 状态接收实际私有连接提交的字节，并与父端独立生成的期望比较。

## 冻结文件

| 路径 | SHA-256 |
|---|---|
| `dayu/host/host_store_v3_operation_contracts.py` | `84b307e0fc03c42595a3a3cc1dd7e5a5181e2a2f9760e402a308e1c23a4441f5` |
| `dayu/packaging/host_store_v3/runtime_broker_handlers.py` | `7ccf5ca5a333121ae657a7b95d90acc8df556d9375957a4c9dcf765a37352817` |
| `tests/application/test_host_store_v3_admin_transforms.py` | `78161c541acd1fed3f2a754d277e635d78d17963b029fc805c484ec7f964b0c8` |
| `tests/README.md` | `36b2d790ead9eb5efc5072abd2421415c8d35be4bea136c4d79802a7d4bcbd75` |

## 验证

- `python -m pytest -q tests/application/test_host_store_v3_admin_transforms.py` 通过 30 项。独立向量覆盖阶段请求、APPLIED、NOOP、只读报告、15 列根，以及由实际 SQLite 回执复算的 A0 和 writer 事务摘要。原生验收覆盖三次提交、零候选、三个写点拒绝、触发器污染、两种 UNKNOWN、错范围和过期、历史报告拼接、UTC 倒退及 boot 重入。
- 九文件回归退出码 0，通过 384 项，跳过 1 项，耗时 35.18 秒。跳过项需要 Linux 原生 SCM_RIGHTS 和 CLOEXEC，此次运行平台为 Darwin。实际输出和 JUnit XML 分别位于 `workspace/tmp/host-admin-transforms-native.1aqn4q2c/implementation-regression.log` 和 `implementation-regression.xml`，SHA-256 分别为 `b3556fa693a2468e49d912f54d236764ba3a25ed08b62e64e39fa91bb4c058d8` 和 `118b7b8ac30fd55e5b96296c5a53d2858a9b1930f89f702acdc355e9ccd02c4c`。
- 对本轮两个源码和新测试运行 Ruff 及 `pyright --venvpath /Users/wsk/workspace/dayu-agent`，均通过。Pyright 报告 0 错误、0 警告、0 信息。`git diff --check` 通过。

此处覆盖原生 CURRENT_FIVE 三段组件和 genesis OPEN 恢复。ABSENT_NO_TRANSACTION、归档前缀恢复、完整 44 项注册表、安装和正式进程准入仍需对应项目验收。
