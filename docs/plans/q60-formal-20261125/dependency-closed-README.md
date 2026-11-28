# Q60 依赖封闭子图实测（历史 v1）

以下计数、摘要与首次运行保持历史口径；当前 provider 原字节补集、全量引用门禁和新实测见
`provider-order-v2-README.md`。历史 `dependency-closed-run-v1.json` 不改字节。

本入口按冻结正文图的 `execution_order` 执行依赖封闭部分，不是连续前缀，也不是正式安装。
原 `run_q60_ordered_prefix`、旧图、源码钉和 SQL 字节均未改动；`installable=false`、`live_acl_verified=false`。

## 当前入口与记账

```bash
source .venv/bin/activate
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_dependency_closed.py -q -s --timeout=3700
python -m pytest tests/cli/workspace_migrations/test_q60_dependency_closed.py -q
```

`utils.q60_dependency_closure.build_dependency_closed_plan(graph, policy)` 只计算声明依赖的闭包；
当前 API 为 `utils.run_q60_dependency_closed.run_dependency_closed_subgraph(engine, root, prepare_inputs=prepare_frozen_v1_inputs, budget_seconds=3600)`；
`prepare_frozen_v1_inputs` 从同模块导入，显式选择历史冻结输入；返回 `DependencyClosedRun`，观察报告读取 `.report`。
新 provider 图使用 `utils.q60_provider_order_v2.prepare_provider_inputs`，不再隐式选择图版本。执行器
在调用方提供的独占隔离 PG16 上核真实 I、逐步执行原文并验后，首错即整根回滚。每 25 个单元再独立读回目录检查点。
函数不提交任何新对象，不读取生产凭据，也不签发 authority/I 回执。

使用默认冻结 `body-order-v2.json`，共 6887 个执行单元、6889 个来源步骤。
闭包分区互斥：6304 可运行、99 直接阻断、484 传递受牵连。
583 是后两类之和，不是再加在 99 之外的第三类。6304 中包含一个严格真实 I 准入单元，不是 6304 条 SQL。
每个 blocked/tainted 单元保留完整 requires、成员及 `blocked_by` 阻断根；不删除原边、不删递归成员、不采用位置排序。

`executed` 是进入核验路径的单元数，包括准入及首个失败；不是 SQL 成功数。
`passed` 只计完整验后通过；`failed` 只计首个失败。
`not_run_blocked`、`not_run_tainted`、`not_run_after_stop` 互斥，均不计通过。
正常记账必须满足 `executed=passed+failed`，且 `executed+三个not_run=6887`。
源码没有被重写为等价 SQL：CREATE、ALTER、GRANT 使用已有类型执行/验后器，递归组使用已有原子组执行器。

## 实际首错

真实 I 探针到第 75 个核验单元停止，原图执行序号为 82：

| 字段 | 实测值 |
| --- | --- |
| executed / passed / failed | 75 / 74 / 1 |
| not_run_blocked / not_run_tainted | 99 / 484 |
| not_run_after_stop | 6229 |
| 通过组成 | 1 个真实 I 准入、70 个原表 CREATE、3 个原 GRANT |
| 失败单元 | `a009:s0003` |
| 对象 | `trigger:dayu_platform.provider_bill_matches.tr_provider_bill_digest_chain_v1` |
| 原 SQLSTATE | `42883` |
| 原消息 | `function dayu_platform.guard_provider_bill_chain_relations_v1() does not exist` |
| 历史安全网原标签 | `Q60_ORDER_EDGE_MISSING:dayu_platform.guard_provider_bill_chain_relations_v1()` |
| 根回滚 | 全目录字节摘要恢复一致，零保留新对象，原 authority anchor 不变 |

失败原件来自 `../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-triggers.sql`：
整份 896 字节、SHA `697d73e69deea2b58233f94d95b17eaa0ccc9dec5a78af340ddac949ab44f1a5`；
selector `[494,681)`、SHA `4c1d4697bc6325c63b6c6cec91e77b98c901d224a2615831516fc50df204a2c7`。
原文为 BEFORE INSERT 触发器并调用该零参数函数；当前 requires 只有真实 I 与 `a015:p0053` 表创建，没有函数提供方前置边。
因此这是跨迁移前置缺失在运行期的实证，不是预算不足或把未执行的目录义务认定通过。
现已按输入来源纠正归因为 `Q60_EXTERNAL_PRECONDITION_MISSING`：旧输入不存在该函数的 CREATE，
不是 selected creator 的图内缺边。原 SQLSTATE/消息和历史观察不改；当前执行器另存原安全网文本，
不能把旧标签继续当作根因。新输入 v2 补入该同交付包原函数，但不改写本历史运行记录。
本轮按首错停止，没有跳过该触发器，没有为继续运行补图、替换函数或放宽 ACL。

## 词法兜底及证明边界

原 pending 子集中有 80 个 PL 正文使用保守词法候选；全部外层正文失败记录为 82，另两项不属该 pending 子集。
80 项中 55 在可运行闭包、2 直接阻断、23 受牵连。本轮实际到达/通过均为 0；55 项均因首错未运行。
这不是 80 个完整函数体已验证的证明，名字候选也不等于 overload/dispatch 绑定。

冻结图的四个 bounded guard 版本仍是 conflict barrier；100→99 不是批准的条件升级链已运行的证明。
独立 `implementation-conflicts-v2.json` 的条件契约不被本入口静默写回原图。
本轮也没有到达 ALTER、递归组或守卫链的成功执行路径，不把已有孤立测试推广成这些单元已运行。

完整报告逐单元保留实际目录/OID/owner 或精确 ACL 转移证据、两次检查点摘要、全部未运行原因及词法子集状态。
它是本次隔离运行的观察记录，不是安装许可；不同新集群可分配不同 OID，必须比较各自根前后摘要，不能要求与旧运行摘要相同。

## 封存与验证输出

`dependency-closed-run-v1.json` 为 4612980 字节，SHA
`de8a3842c168dfbf1f6ea430e8ca80b81c1514bdac8d32dd5ae1dc7cb246966f`。
观察来自 `workspace/tmp/q60-dependency-closed-accepted.log` 的原始 `Q60_DEPENDENCY_CLOSED_RESULT`，
只作 JSON 排序/缩进/ASCII 转义，不改字段或来源 SQL。
图 SHA 为 `164077b700f2cbe9a896329f1c3058d452f2416fc37db261d23b16c62a56d043`。
本次新增闭包计算源码 SHA 为 `014e1b36d0861f5c33b053d123314090ea46cd5c325e2cdf6a1ce0e8e03c7073`，
执行入口源码 SHA 为 `93d594ed36ef5db6b4f276a28bdb9b207f42722e13ee7d1bbc92408cb9050d09`；
这是本次源码身份留痕，不是修改旧 F0 或旧候选执行器的冻结基线。
本根执行阶段耗时约 14.46 秒，没有耗尽 3600 秒预算。
根前后完整目录摘要均为 `997467115cac859266c438a1eb5ed1829039d18eb76c5f2648e516defb7513e0`。

实际命令输出：

- 完整真实 PG 文件：`1 passed in 35.15s`。这表示首错/记账/回滚验收通过，不是子图全部安装通过。
- 新闭包纯测试、准入失败回归和架构测试：`309 passed in 30.86s`，分别为 30、3、276 项。
- 五个新增源码/测试文件目标 pyright：`0 errors, 0 warnings, 0 informations`。
- 完整 `tests/cli/workspace_migrations`：`554 passed, 1 skipped in 196.71s`，日志
  `workspace/tmp/q60-dependency-closed-workspace-final.log`；`git diff --check` 无输出、exit 0。

独立 review 曾发现执行根准入失败时空 current 造成 KeyError、掩盖原数据库错误；现已在准入前建立运行记录，
仅真实准入和前像通过后才标记 I 成功。3 个禁网 mock 分别注入锁、准入、前像读取的 `40P01`，
断言原码/消息保留、第三根恢复核验、`executed/passed/failed=1/0/1`，并且零后续 SQL。
这三项是纯 mock 证据，不冒称真实 PG 死锁验收。
