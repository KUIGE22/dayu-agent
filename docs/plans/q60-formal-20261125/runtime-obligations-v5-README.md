# Runtime obligations v5：I1 运行内来源通道

本版是 v4 的显式后继，保留 v1–v4 的 JSON/README 原字节。
`runtime-obligations-v5.json` 为 **4202177 bytes**，SHA256：
`c2ac68683a8f492cd77d278e924ca91fff2ee3275927ba5aee8100255ee0feb4`。

## 当前检查与权威边界

- 原 767 项义务、4项 extension、13项 replacement、25项 ACL、13项 generated、全部 check_contracts、静态重放和来源二次读回检查不变。runtime_verified_steps=0、runtime_validation_status=not_run、installable=false。
- v1–v4 逐版核验独立固定的 JSON/README 字节，不要求历史源码继续匹配当前文件。v5 对当前源码使用独立固定 pin，拒绝单字节漂移和未列明 pin 更新；禁止从现读目录自签权威。
- `q60_obligations_v5_pins.py` 是本版独立信任根。audit 自身是受 pin 输入，避免把自摘要嵌入同一文件的循环。
- 来源登记只由真实执行器的类型验后产出，完整后像直接进入运行内账本；报告摘要不提供任何导入认证接口。
- 下一步重核当前对象并推进受控序号；Owner/ACL/签名/完整依赖或关系列漂移撤销旧登记。任意子事务回滚保守撤销全部登记，根结束永久撤销；目录恢复不复活。
- 正文通过 `q60_body_contract.TrustedPredecessors` 只读协议消费，并拒绝字典/自签能力。必须同时有对象引用图边、已完成创建步骤、有效登记、当前对象及同一物理连接/根事务；运行私有 HMAC 检出登记污染。
- 新闭域只证明限定普通 SQL 整数/布尔单标量调用或 ONLY 单普通表列投影。复杂类型、集合、默认/变参/多态、转换、RLS/view/一般重写、递归组普通前驱仍拒绝。所有原类型/正文守卫继续执行，没有用局部证明旁路原 guard。

## 授权来源后继

| 来源 | v4 pin | v5 pin | 为什么不更宽 |
|---|---|---|---|
| `utils/audit_q60_pending_obligations.py` | 41600 / `6b5355207b5cb1beb0763c2ce49e37415d9bcdf1ad7058608d2b8c2c2ae458d1` | 42763 / `68465229686e13288fa1c5a24fa9b8d151dbd78fba040f438ba8173f198fe876` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/q60_body_contract.py` | 首次纳入 | 5922 / `d647bebdf08ba802e96041ea1e20928e97cec6c6d6bc9ac3d5135bb0e8a0dfa0` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/q60_body_trusted.py` | 首次纳入 | 19974 / `b6f0a802f2c5b99ad48aa6c2c40a73fd0c7054eeed20353cc8f6ff0ea890f01f` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/q60_order_runtime.py` | 7370 / `9be484d63dc50903d2822ec5a92d76fd51bc053f196d5d4b7df28347d702000c` | 7729 / `d283f93de4618bd5083086d14736c56d44534ec94733006b3965a16fee7718ee` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/q60_provenance_registry.py` | 首次纳入 | 13774 / `dcdb37d1970bffc8ba2264b7cfe5ab21463d280df3e8dd22201b437582cba4be` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/run_q60_dependency_closed.py` | 首次纳入 | 18150 / `6ac35be1f0910e70e5ac8b2a49ea24fdda240ad531a425a41728a27e73761124` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |
| `utils/run_q60_ordered_prefix.py` | 18556 / `0712a7dffa1ea78423f14f6e65e40c7ee3b5eefedfc50743d830d0a8681fb864` | 19293 / `df0629b2beda357467526dcd6629ec508220734c057b1bc46b2dfe4432334439` | 保留旧拒绝门禁；增加运行内来源与生命周期约束或固定其来源。 |

其余所有 v4 input_pins 保持原值；无批量采样更新。v5 不把49项静态结算升级为运行验收。

## 修改既有测试的逐项说明

| 测试 | 改前 → 改后 | 为什么不更宽 |
|---|---|---|
| test_frozen_manifest_reproduces_without_altering_independent_pins | v4当前报告/固定摘要 → v5当前报告/独立固定摘要 | 字节重算、每项源码pin、运行权威否定和767义务断言全部保留。 |
| test_unlisted_pin_update_is_not_silently_adopted | 对当前v4输入非法改pin → 对当前v5输入非法改pin | 拒绝未授权更新的断言原样保留；生成器仍保留v4授权集合检查。 |
| test_default_cli_really_validates_v4_without_mocked_report | 真实默认CLI核v4 → 真实默认CLI核v5 | 独立进程、禁止网络、767/100/0统计断言不变，仅更新当前版本。 |
| test_v4_preserves_all_v3_inputs_and_records_exact_successors | 当前fixture是v4 → 显式固定历史v4 | 保留所有原v4对v3的集合、pin、handler及义务断言；新增test_v5_keeps_all_old_obligations_and_fixed_history另核v5对v4全部义务不变。 |
| test_historical_snapshot_and_readme_single_byte_drift_still_rejected | 版本分派仅1–3 → 增加v4 | 原全部变异拒绝不变，新增v4 JSON/README两项单字节变异，修正错误分派而非删测。 |
| test_unknown_historical_version_is_rejected | 未知版本样本4 → 样本5（v4现为合法历史） | 保留0/布尔/未知版本拒绝断言，另逐版验证v1–v4合法历史；未删除负例。 |

新增两份专属测试覆盖真实执行器产出、污染登记、伪地址、失效、无图边、未来步骤、owner/ACL漂移、子事务替换回滚及根结束；v5新增来源逐份单字节漂移拒绝。

```sh
source .venv/bin/activate
python -m utils.audit_q60_pending_obligations
python -m pytest tests/cli/workspace_migrations/test_q60_pending_obligations.py tests/cli/workspace_migrations/test_q60_provenance_registry.py tests/integration/investment/test_b0_q60_provenance_registry.py -q --override-ini addopts=''
```

PG测试自建 `postgres:16.14-bookworm --network none`，无端口发布或宿主挂载，结束清理自有容器及匿名卷；不连接项目数据库，不启动v7或完整集。
