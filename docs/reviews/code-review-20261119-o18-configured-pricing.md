# O18 定价封存合并证据复审

**通过。开放 H/M/L = 0/0/0。** 本次复核支持在隔离合成范围内接纳这一份 O18 封存候选。复核从磁盘重算冻结身份、逐一核对回执工件、检查运行脚本与对应测试源码。

## 冻结身份

- 工作树 `/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/Primary-O18-Pricing-worktree-20261119`。基线 HEAD `69c7e9935ff9449c62677165fc21b15e8ec6fb80`，tree `1ee6a71232fc66490ff4565b8181546435d0dae7`。
- `git diff --binary HEAD` SHA-256 `efc3b49b81355d6a1885cdc17b35ba3759351ceaa9fbdf440e0d57f464bbaf2e`，逐字节等于 [冻结 diff](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/candidate-diff.patch>)。Git 状态、18 个源码及前驱 pin 和 `git diff --check` 均核对通过。原生 runner 在运行前后核对相同 HEAD、tree、工作树状态、二进制 diff 和文件摘要。 [运行脚本](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/run-final-native.sh>) · [运行前核对](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/final-native-preflight.log>) · [运行后核对](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/final-native-postflight.log>)
- [聚合验收回执](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/validation-receipt-20261119.json>) SHA-256 `02e16c2d8de8e9c0047d6fa37c7d304d9a38f5ab223d78c2e5573d3aaa35cd13`，其中 75 个工件摘要全部匹配。回执首行的 `Q18 named owner` 是标签笔误，实际入口和 10 个节点明确绑定 O18 `seal_model_pricing_snapshot_v1` 与 Q25。 [原生节点日志](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/final-native.log>)

## 原生覆盖

PostgreSQL 16.14，O18 最终 10 通过、0 跳过。日志中的 10 个完整节点与回执逐项同序。日志 SHA-256 `71fb82a96e8dc7fb8a066d30b02d07c6adc8752ccd8c3bfa0a2f0b57f952d385`。 [最终原生运行](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/final-native.log>)

| 节点 | 验收事实 |
| --- | --- |
| `test_o18_commit_ack_recovers_exact_c2_price_after_expiry_and_parent_freeze` | 受限 LOGIN 从 provisional DRAFT 真提交后断开原连接并丢 ACK。独立 app 按完整键读 Q25，原 O32 查询经合成 Q29 完整外键读同一行。新后端在价格过期、Q24 冻结后按原请求精确重放，封存时间与快照保持一致。 |
| `test_o18_lower_closed_bytes_and_tenant_login_authorization` | 核对独立租户、真实 LOGIN A 同时替换 GUC 与参数后的拒绝、非规范字节与原件拼接的精确失败、零持久差异。 |
| `test_o18_fresh_time_predecessors_and_future_interval` | 覆盖非 ACTIVE、过期、反向/空窗口、无限和越界创建时间、历史 seal 早于创建或等于窗口末端。用同一物理后端的非 UTC、非 ISO 默认值封存和重放年 9999 上限，确认事务后恢复原默认值。 |
| `test_o18_q24_original_guard_and_share_waits_for_nonkey_freeze` | 原 Q24 身份改写被守卫拒绝，原生阻塞记录证明同一 Q24 行的状态变化等待。 |
| `test_o18_same_key_and_overlap_use_real_postgres_wait_and_exact_exclusion` | 同键并发与原排斥约束并发等待、唯一封存和精确重放，重叠失败由规范约束返回。 |
| `test_o18_original_acl_and_staged_role_grants` | 真实受限角色、原角色与维护角色的矩阵，检查直接 DML 拒绝及原读权限。 |
| `test_o18_cancel_before_commit_keeps_whole_draft` | 写入后在真实 COMMIT 前断开，DRAFT 快照完整保留，原请求后续可以成功。 |
| `test_o18_install_rejects_original_directory_drift_atomically` 三个参数 | Q24 guard、ACTIVE 索引和额外 Q25 trigger 漂移均阻止安装，原约束与目录未产生部分安装结果。 |

- 原生现有回归 4 通过，覆盖 Q33 半偶向下、半偶向上和超 HOLD 回退 MAX，以及 B1 四个原生 correlation 调用和 ACL。不与 O18 的 10 项合计为新的封存场景。日志 SHA-256 `a4bd32a7db2635db447084a0478729705ee8554b6502e41ed65ec7b53ae518ef`。 [原生回归](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/unchanged-native.log>)
- 本机价格与 C2 合同套件 661 通过、2182 未选。Ruff 通过，Pyright 0 errors、0 warnings、0 informations。日志 SHA-256 `b41485b4521bb206dd1df12f875fc2189db4e82e033fe6766625074e787700dd`。 [本机测试](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/final-host.log>) · [Ruff](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/ruff.log>) · [Pyright](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/pyright.log>)
- [物理资格回执](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-native-runner.1SWUZ3/physical-qualification-receipt-20261119.json>) SHA-256 `0d7b2b450ff1bffb0a99b583099c6dad98fdd5f33e77d87d2deb7a99bdd93bbd`，45 个工件摘要全部匹配。三个通过项覆盖原 Q25 守卫与身份和区间约束、HX-154 元数据改名与回滚、Q24 lock-only 角色权限和真实等待。此前诊断结果保留于工件中，最终通过数取自对应最终日志。

## 隔离和适用范围

运行脚本固定隔离 Docker context，清除外部数据库连接覆盖并在执行前后复核空闲基线。容器、网络、卷、Colima profile 和 Docker context 前后清单逐字节匹配。清理退出码为 0，记录核对专用 guest 无宿主挂载、拆除专用 VM 和磁盘、删除指定临时 pytest 根。 [清理脚本](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/cleanup-guest.sh>) · [专用磁盘清理](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/cleanup-owned-disk.log>) · [宿主临时目录清理](</Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/f0-quiescence-resume-plan-20261118/primary-o18-seal-native.obAtfj/host-cleanup.log>)

结论限于合成 Q24/现有 Q25 草案的真实 O18 封存、精确回读、失败路径和既有消费者兼容。O32 读回所需 Q29 由合成夹具按完整外键生成。O19 实际 HOLD、O20 实际 bind、Host 启用和真实 provider 调用留在各自独立验收。本次聚合复核只读源码和运行证据，唯一新增产物为此复审记录。
