# 批次一交付与实测结果

日期：2026-11-24。结论：**批次一独立起库可行性验证失败；不能据此推进其余六批。**

## 交付边界

新增 `utils/install_preal_predecessors.py` 和 `preal-predecessors-batch1/` 九份原字节 SQL。接口与交接书 §2 相同；只有一个固定资产根，没有外部路径参数、测试模块依赖或新增业务 SQL。全部摘要在 DDL 前核对；安装持有现有迁移锁，不使用保存点，不自行提交；执行或 Python 校验失败都会回滚调用方根事务。

按源码的中间阶段逐步检查 V6 函数 owner/有效 ACL 和请求表 ACL/RLS，P1 步检查七张表的 ACL/RLS，phase 步额外检查三份守卫函数 ACL。**因为 X1 在第一个 DDL 即失败，后续成功路径和 ACL 校验没有取得实际数据库通过证据。**

没有修改 `tests/`，没有修改 `utils/install_shadow_o20_recovery_staging.py`。后者核对摘要为 `f7128f0bd7b918669d9815542310ae23c33a97a29f92a27682fb3567cb8914c7`。此交付只涵盖九份；没有补装 bootstrap、原生订单或其他批次。

## 问题一：两份 P1 哪份为准

**二选一的前提不成立。它们是不同子图的节选，不能按文件名合并。**

已存在的 `workspace/tmp/preal-dep-graph.json` 中，`p1.sql` 的四个引用方实际解析如下（没有重新运行闭包调查）：

| 引用方 | 实际文件 | 固定 SHA-256 |
|---|---|---|
| `test_b0_experiment_phase_guards.py:39–41` | `q03_q06/p1.sql`，随后 `q11_q12_q14/p1.sql`，最后 `q11_q12_q14/phase.sql` | P1 分别 `eef51a3313248f653421a878996038146eb9a88ac89b147bcbfe431646313c0e`、`1d20303a7261be1eb4ca7178864311b117b562b1fe68ddcd9bb6bdfb88d843d1` |
| `test_b0_snapshot_storage_guards.py:30–34` | `q03_q06/p1.sql` | `eef51a3313248f653421a878996038146eb9a88ac89b147bcbfe431646313c0e` |
| `test_b0_portfolio_genesis_foreign_keys.py:24–25,92–101` | `q15_q74_genesis/p1.sql`，前置 fixture 是 experiment phase | `e2ba3dc7120b79f207d81a3425751cf10b99beaa05c11f4995a00b1c6ea1d677` |
| `test_b0_opening_cash_lot_identity.py:26–27,50–57` | `q16_q17_opening/p1.sql`，前置 fixture 是 portfolio genesis | `2ca7875008c8a3c2bd03af6c7ca4c4fd0841e0c281fcf3b8980c7f3126ffd58b` |

`q71/p1.sql` 的直接引用方是 `test_b0_q71_physical_guard.py:29–34,68–86`，内容创建成本集合/条目及 owner。它不在上述四个引用方中。

因此交付清单将唯一 P1 槽明确修正为 **phase 直接使用的 `q11_q12_q14/p1.sql`**，摘要由原引用方钉死，复制前后均核对。此修正保持九份规模，但没有声称该槽能涵盖其他 P1 子集；尤其它不包含 `q03_q06/p1.sql` 创建的 owner 和父表。

## 问题二：九份能否独立安装

**不能。** 独占 PG 16.14 的空库上，第一份 `001_schema.sql` 的 `CREATE SCHEMA ... AUTHORIZATION dayu_platform_function_owner` 即报 `42704`，owner 不存在；根事务已撤销，独立连接读回无任何项目 schema、role、relation、function 或 type。

这不是摘要或网络问题，九份摘要均匹配。将 P1 换成 q71 也不能凭空提供 `dayu_platform`、组织/用户、作业和提案表；q15 文件更不创建 owner。`001_schema.sql:39–44` 的外键直接依赖这些既有关系。不能通过简单换序修复。

原 V6 真实安装调用方 `test_b0_shadow_execution_v6_boundary.py:124–150` 先装完整 bootstrap 和 `original395-native-order.sql`，随后才装 V6 七件套；phase 的调用方则先运行原 0008，再装两个不同 P1。这些是不同安装分支，不能将 import 图中的同名文件和并列分支视为一个线性可共装闭包。

## X1–X4 实际结果

镜像使用本机现有 `postgres@sha256:64154d0babcb1741988719e703419af0382b19953706149f9872fbd0f438efa8`，`--pull=never`。新建独占容器 `codex-preal-batch1-20261124`，只绑定回环随机端口；未接触既有服务，验证容器及其临时卷已清理。库 `preal_batch1`，实测 `server_version_num=160014`，系统标识 `7711692878616023079`，库 OID `16384`。

| 验证 | 实测结果 | 判定 |
|---|---|---|
| X1 空库安装 | 9/9 摘要匹配；第 1 步缺失 owner，`42704`；根事务回滚，目录对象为零 | **失败** |
| X2 重复安装 | 第二次确实调用；仍在第 1 步缺失 owner；对象仍为零。没有第一次成功安装，因此未验证重复已安装对象的拒绝 | **受 X1 阻塞，未通过** |
| X3 末步失败 | 为 `phase.sql` 的第一次执行注册异常注入；实际在第 1 步先失败，末步钩子未触发。根事务回滚，对象为零，但未证明“前八步已写入后全部撤销” | **受 X1 阻塞，未通过** |
| X4 错误目标 | 库名、系统标识、OID 分别单独设错，3/3 均抛安装异常，DDL 调用数均为零，目录对象为零 | **通过** |

补充验证：ACL 两条读回查询已在 PG 16.14 系统目录执行，语法通过；这不代表目标 ACL 成功路径通过。仅在读取端将最后一份资产模拟为损坏字节，不修改文件，安装器在零 DDL 时拒绝；无事务、保存点、物理自动提交三种连接全部在 DDL 前拒绝。没有用这些补充验证替代 X2/X3。

结构化原始结果：[batch1-codex-validation-results.json](batch1-codex-validation-results.json)。复现脚本位于 `workspace/tmp/preal-batch1-validation-20261124/verify_batch1.py`，使用工作树 `.venv`，从仓库根运行 `python -m workspace.tmp.preal-batch1-validation-20261124.verify_batch1`。脚本使用本轮容器映射端口，容器清理后重跑需重建同版独占实例并更新脚本 DSN。

## 类型检查与文档

使用 `.venv` Python；环境原无 pyright，经阿里云源安装后执行。最终新增模块定向 pyright 为 **0 errors / 0 warnings**。全仓扫描为 305 errors / 0 warnings，分布于其他 37 个文件；排除且仅排除新增模块、保持同一项目导入根和解释器的基线扫描也是 305 errors，**两份完整诊断列表逐项相同，新增诊断为零**。不能将全仓检查记为通过。

摘要对比见 [batch1-codex-pyright-comparison.json](batch1-codex-pyright-comparison.json)，完整两份诊断和基线配置保存在本轮 `workspace/tmp/preal-batch1-validation-20261124/`。`git diff --check` 通过。资产包 README 已同步当前调用契约和失败状态；未改动其他 README 的既有用户工作流。

## 问题三：扩到七批的主要风险

1. **资产身份丢失。** 原图按匹配到的 SQL 文件名字面量聚合，`p1.sql` 的目录、摘要、安装分支和顺序被折叠；原先“75 个去重资产”不能直接作为生产安装清单。
2. **不同分支不能机械共装。** 完整 bootstrap 与测试节选会重复创建同一对象，部分 fixture 还有条件跳过和增量 GRANT；需要按真实安装入口区分完整前驱与替代子集，不能靠多收集文件解决。
3. **单根事务与原资产事务边界冲突。** 完整 bootstrap 的第 2 行是顶层 `BEGIN`，第 16471 行是 `COMMIT`；原 V6 调用方使用 AUTOCOMMIT 装 bootstrap/native。直接把这些原字节拼进新的根事务会破坏整体回滚契约。
4. **ACL 和运行证据不能由摘要替代。** 后续逐阶段 ACL、角色成员关系、列权限及真实业务调用仍须独立验证。当前尚无成功安装证据，也没有 P-REAL 端到端验收。

应先重新评估方案 A 的批次边界和路径级资产清单；本轮不扩展其他批次，不补写 DDL，不更改现有 P-REAL 路径。
