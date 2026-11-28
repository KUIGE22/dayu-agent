# 六项能力隔离验证证据矩阵

本文件只记录一件事：六项能力各自的真实集成测试在隔离 PostgreSQL 上跑了什么、通过多少、失败哪些。
数字来自 `workspace/tmp/run_capability_groups.py` 的逐组顺序执行，原始日志见各行的日志列，
结构化结果见 `workspace/tmp/capability-runs.json`。

本文件不复用上一轮（2026-11-27 08:00 之前）的任何数字。上一轮结果已由本轮逐组重跑替换。

## 本轮运行

- 运行方式：`python workspace/tmp/run_capability_groups.py`，每组一次全新隔离集群
- 集群镜像：`postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`（16.14-bookworm），仅绑 127.0.0.1 随机端口
- 六组均已落定：通过 142，失败 9，错误 0，合计 16945.6 秒
- 前五组通过 100、失败 0；第六组（确定性交易提案）42 通过 / 9 失败，未达成 `failed=0`，
  失败全部落在隔离 PostgreSQL 宿主时钟非单调上，见“边界”一节

## 逐能力

| 能力 | 测试文件数 | 通过 | 失败 | 错误 | 耗时(秒) | 日志(本轮) |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 不可变数据 | 2 | 2 | 0 | 0 | 195.6 | `workspace/tmp/capability-84925249.log` |
| 研究评估 | 3 | 27 | 0 | 0 | 1633.7 | `workspace/tmp/capability-46325230.log` |
| 确定性交易提案 | 2 | 42 | 9 | 0 | 14785.9 | `workspace/tmp/capability-42322978.log` |
| 模拟成交与独立账本 | 7 | 23 | 0 | 0 | 211.5 | `workspace/tmp/capability-20254773.log` |
| 统一收益风险成本 | 1 | 1 | 0 | 0 | 7.8 | `workspace/tmp/capability-63195935.log` |
| 人工决策闭环 | 2 | 47 | 0 | 0 | 111.1 | `workspace/tmp/capability-16556629.log` |

日志文件名由 `run_capability_groups.py` 按能力名的进程内哈希生成，同一能力重复运行会得到不同文件名，
因此每轮必须记录当轮实际路径，不能沿用上一轮的日志路径。

## 本轮修掉的失败

### 模拟成交与独立账本：O01/Q29 时序断言误报

上一轮该组为 22 passed + 1 error，错误节点：

```text
ERROR tests/integration/investment/test_b0_settlement_job_recovery.py::test_recover_economic_commit_with_original_terminal_job_receipt[economic-then-cancel]
AssertionError: O01 committed_at=2026-11-27 00:35:16.534346+00:00 precedes Q29 created_at=2026-11-27 00:35:16.673396+00:00
```

根因是容器宿主机（Colima `default` 配置，Lima + Apple Virtualization.framework，`vmType: vz`）的
`CLOCK_REALTIME` 非单调：夹具先按库钟写入 Q29 的 `created_at`，随后提交 Q01，两次读数之间虚拟机时钟回跳，
触发 `tests/integration/investment/o28_research_parent.py:285` 的时序守卫。守卫本身正确，
错的是夹具没有为回跳留出追平窗口。

修复：在 `tests/integration/investment/test_b0_native_assessment_lineage.py` 的
`commit_fixture_assessment` 中，Q29 插入之后、Q01 提交之前调用
`db_clock_fixture.wait_clock_after`（有界，上限 2 秒），与 `o08_native_buy_policy_parents.py:477`
既有做法一致。修复后该组 23 passed、0 failed、0 error。

## 失败节点

前五组无失败节点。第六组 9 个失败节点全部是
`test_b0_o26_eligible_preproposal_sources.py::test_o16_assembles_market_evidence_for_complete_mixed_cohort`
的参数化分支：

```text
[proposal] [member-buy] [costed-buy-sell] [fallback-outcome] [fallback-buy-outcome]
[rejected-buy-outcome] [citation-rejected-buy-outcome] [cancelled-sell-batch] [fallback-sell]
```

报出的守卫分别是 `PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION`、`O26_PROPOSAL_SOURCE_INVALID`、
`O26_PROPOSAL_RANGE_INVALID`、`SYNTHETIC_BRIEF_SESSION_INVALID`、
`COMMON_FORWARD_RETURN_APPROVAL_INVALID`、`STAGED_O02_O08_INTAKE_INVALID`、
`ASSESSMENT_LABEL_SOURCE_INVALID`，以及一次 `o15_worker_cli_fixture.py:86` 的退出码非零。
逐条读守卫实现，触发点都是“把先前写入的时间戳与现场读到的 `clock_timestamp()` /
`statement_timestamp()` 比较”，见下一节。

同一组连续四轮数字：50/1、45/6、46/5、42/9（通过/失败），失败集合逐轮不同，
四次运行之间测试代码与 SQL 均无改动。

## 边界

- 本机容器宿主机的 `CLOCK_REALTIME` 非单调，已直接测量确认，不是推断：
  - 宿主 macOS 时钟 70 秒 1110 次采样，向后跳 0 次；
  - 虚拟机（`colima ssh` 内）`systemd-timesyncd` 运行中，约 55 秒 1111 次采样向后跳 6 次，
    每次 123–192 毫秒，间隔约 9 秒；
  - 停掉 `systemd-timesyncd` 后降到约 219 秒 4393 次采样向后跳 2 次（每次 47、167 毫秒），
    说明 NTP 是主要但不是唯一来源；
  - 同一进程内同时读 `CLOCK_MONOTONIC` 与 `CLOCK_REALTIME`，向前跳时单调钟连续推进，
    只有墙钟回退，因此这是软件步进而非虚拟机暂停；
  - 60 秒窗口内宿主与虚拟机流逝时间差 −0.007 秒（−114 ppm），净漂移可忽略，
    不是频率偏差，而是周期性校正。
- 生产守卫本身正确：`clock_timestamp()` 与 `statement_timestamp()` 按定义不保证单调，
  “后写行不早于已封存行”这类不变量在墙钟回退时必须报错。因此第六组的 9 个失败是
  环境事实被正确捕获，不是产品缺陷，也不是测试缺陷。
- 测试侧 `wait_clock_after`（上限 2 秒）在该环境下不可能收敛：一次追平之后，
  NTP 开启时不到 10 秒就会再次回退，这也是四轮数字 50/1、45/6、46/5、42/9
  逐轮发散、失败集合互不相交的原因。
- 因此第六组的 42 通过 / 9 失败只代表“该宿主机宿主时钟条件下”的结果，
  不能作为确定性交易提案能力已达成 `failed=0` 的证据；需要在时钟单调的宿主上重跑才能定论。
- 这是能力级验证，不是全量回归。全量回归规模 2600+ 用例，在本机窗口内无法完成，
  且历史全量结果受 Q60 区域阻塞，不能作为能力证据。
- 选样口径：每个能力只取能端到端走通该能力闭环的集成测试文件，
  用例清单与 `docs/plans/project-status-20261126.md` 逐能力证据行一致；
  `tests/integration/investment/` 下另有 298 个 b0 集成测试文件属回归面，不在本矩阵内。
- 通过不等价于已接通：六项能力各自仍缺的正式安装器、实库验收与前端汇合见
  `docs/plans/project-status-20261126.md`。
- 全程未接入真实资金与券商下单；未启动正式安装，未改动 Q60 pins。
