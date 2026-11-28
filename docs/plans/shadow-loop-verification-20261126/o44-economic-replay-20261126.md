# O44 经济重放与确认丢失恢复验收记录（2026-11-26）

## 结论

在隔离 PostgreSQL 16.14 上，O44 完整经济重放与"提交成功但确认丢失"恢复**两组全部通过**：12 个测试通过，0 失败，用时 6.03 秒。

这是 shadow-only 决策闭环的第一步验收点，验收对象是**运行时已接入的 O44 候选实现**，不是规划文档。

## 验收环境

| 项 | 值 |
| --- | --- |
| 代码基线 | `270a30e5`（gateflow: accept plan for O20 expanded strict remediation） |
| 工作树状态 | 有未提交改动（331 个路径），测试结果对应"基线 + 当前工作树"，不对应干净提交 |
| 数据库 | 隔离容器，镜像 `postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`（16.14-bookworm） |
| 隔离方式 | `tests/integration/investment/conftest.py:307 _start_cluster()` 自建集群，随机容器名 `dayu-slice11-pg-*`，仅绑 127.0.0.1 随机端口，按 label 清理 |
| 外部依赖 | O44 归档 `workspace/tmp/full88-native-original-schema-bootstrap-v2-parent-source-20261025`、`full88-original-settlement-writer-corrective-v2-20261025`，均存在 |
| 断言前置 | `server_version_num = 160014` |

## 执行命令

```bash
source .venv/bin/activate
python -m pytest tests/integration/investment/test_b0_o44_replay.py \
  tests/integration/investment/test_b0_o44_replay_runtime.py -m integration -v
```

## 逐项结果

| 测试 | 覆盖 | 结果 |
| --- | --- | --- |
| `test_b0_o44_replay.py::test_o44_runtime_catalog_keeps_private_owner_and_physical_foreign_keys` | 运行时目录保留私有 owner 与物理外键 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_commit_ack_loss_replays_retained_winner[current-head]` | 提交成功但确认丢失，head 未推进时重放保留原赢家 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_commit_ack_loss_replays_retained_winner[later-head]` | 提交成功但确认丢失，head 已推进时重放保留原赢家 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_replay_rejects_stale_head_without_appending` | 陈旧 head 重放不追加 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_new_commit_rejects_invalid_existing_ancestor[receipt-id]` | 无效既有祖先（回执 ID）拒绝新提交 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_new_commit_rejects_invalid_existing_ancestor[operation-kind]` | 无效既有祖先（操作类型）拒绝新提交 | PASSED |
| `test_b0_o44_replay_runtime.py::test_o44_lot_matches_economic_anchor_before_head_cas[operation_kind-first]` | LOT 在 head CAS 前核对经济锚点（首次写入·操作类型） | PASSED |
| `...[operation_kind-replay]` | 同上（重放·操作类型） | PASSED |
| `...[manifest-first]` | 同上（首次写入·清单摘要） | PASSED |
| `...[manifest-replay]` | 同上（重放·清单摘要） | PASSED |
| `...[operation_time-first]` | 同上（首次写入·时间） | PASSED |
| `...[operation_time-replay]` | 同上（重放·时间） | PASSED |

## 覆盖到与没覆盖到

覆盖到：
- 新经济提交与重放沿 Q15 头回溯完整前驱三元组，核对 Q74 回执总数、确定性 UUID、各序号允许操作类型与摘要。
- 重放用原回执前驱重建请求；字节冲突报 `23505 / ECONOMIC_IDEMPOTENCY_CONFLICT`，链失配报 `23514 / ECONOMIC_COMMIT_CHAIN_INVALID`。
- LOT / RESERVATION 在首次写入与重放两侧都核对经济提交回执的操作类型、清单摘要与时间，失配报 `23505 / PROJECTION_IDEMPOTENCY_CONFLICT`。
- 提交成功但确认丢失后的恢复：不再追加第二条经济回执，保留原赢家投影。

没覆盖到（不得据此声称接通）：
- 独立历史投影重放未重验锚点对当前 Q15 头的祖先关系。
- 目标部署的原 owner 执行与行锁权限未核对。
- 这组测试证明的是 O44 运行时正确性，不等于 `dayu-cli init` 端到端安装通过。

## 复算

```bash
cd <worktree> && source .venv/bin/activate
python -m pytest tests/integration/investment/test_b0_o44_replay.py \
  tests/integration/investment/test_b0_o44_replay_runtime.py -m integration -q
```
