# Q60 provider 原字节补集与全引用闭包实测

以下为历史 v2 封存观察，不覆盖其 JSON 或摘要。当前原 p1363 精确列空转换修复与新实跑见
`identity-cast-README.md`；同一探针文件现在断言该原约束通过，不再以它为预期首错。

本单元执行的是 `dependency_closed_subgraph`，不是连续前缀或正式安装。
`installable=false`、`live_acl_verified=false`；没有提交新对象、签发 I 回执或扩张既有 ACL。
历史输入、顺序、观察 JSON 及 staged/PREAL SQL 字节不改。旧 `dependency-closed-README.md` 明确保留历史口径。

## 原字节输入

新 `formal-input-manifest-v2.json` 保留旧252资产字段及原文件钉，独立增加精确选择器补集。
完整成本来源原生解析共20个 CREATE、20个 OWNER；旧选择已覆盖14对，本次补6对、12步：
`provider-input-v2:c14/o14,c15/o15,c16/o16,c17/o17,c19/o19,c20/o20`。
分别是 pending、availability、match、operation identity、provider chain guard、security denial guard。
原第18个 model-cost guard 已在旧选择中，不重复加入；旧 selector 只少两个外部 LF 的事实单独记录。
每个函数的原 prosrc SHA、CREATE/OWNER 原字节选择器、作者20函数声明见新输入清单及 `provider-input-v2-README.md`。

pending 原正文6156字节，SHA
`dfd2a922ce5276287c42a2489fbd1cdc770db4fe947209a9e6bdbe288bb39a7a`，
与冻结 O31 conflict SQL 的原断言一致；断言 span `[16472,19755)`、摘要字面量 span `[17460,17524)`。
这里只读原 O31 钉，不改 O31，也不以 O31 冒充创建提供方。
新图对全部20个函数重新核 source prosrc 与所选原定义的摘要一致，不只比名字。

## 真正的执行顺序与引用门禁

`install-order-v2.json` 为6901个来源步骤，`steps` 顺序只表示来源 provenance。
实际执行只能使用 `execution_order/execution_units`：6899单元，原三个互递归成员仍合为一个原子单元。
原同源相邻边不回添；保留已证明对象边，补 native 对象引用与正文边，不靠 source 排序或随机顺序解环。
唯一含环 SCC 仍为 `a000:s1413/s1686/s1766`，收为批次后执行环为0、原子拓扑成立。
图与顺序中的每条 requires 完全同步；每一步继续使用原运行期前驱断言及各类型原文执行/逐字段验后器。

原 `a009:s0003` 触发器现在明确 requires `provider-input-v2:c19` 与其原表前驱。
新执行序为 guard CREATE 6892、触发器6894，而不是旧图的82；本次首错发生在1379，二者均未到达。
这证明输入/图缺口已修正，**不证明该函数、触发器或补集12步已真实安装通过**；12步全为 `not_run_after_stop`。
旧42883根因归因为 `Q60_EXTERNAL_PRECONDITION_MISSING`，原安全网标签另存，不把外部提供方遗漏继续称为图内缺边。

同一原准入根先核真实0010/I、M3 0009，再捕获实际目录，准备输入后再次比对目录不变。
基线捕获模块自身只 SELECT；传递调用保留原 F0 authority/parent 固定 LOCK，不绕过原准入协议。
目录存在只证明 presence，不签发 authority、不决定候选实现，不等于 overload/dispatch 或 live ACL 绑定已验证。

全量原引用127120条，按对象/consumer/phase压为25812组；重复次数、全部原引用规范字节摘要多重集、来源索引均保留。
构图和阻断使用压缩前的全部原引用，压缩不是删边，也不是可逆明细；可用固定来源和提取器重放原记录。
`body-order-v3.json` 内完整清单字段：

| 字段 | 当前证据与处置 |
| --- | --- |
| `reference_inventory` | CREATE、触发器 EXECUTE FUNCTION、类型、关系、FK、策略、视图及正文引用的来源化盘点 |
| `real_I_reference_baseline` | 本次真实 I 的 OID/classid/owner/目录行与原头，不使用诊断父链 |
| `external_preconditions` | 77条原因/阶段记录，36个 kind+name 目标、30个消费者；全部直接阻断并传播牵连 |
| `reference_scope_unresolved` | 62条：31动态registry、28动态SQL、3原生操作范围未知；涉及27个直接门禁步骤 |
| `deferred_presence_requirements/blockers` | 存储正文延后探针另记 readiness；硬边与延后可用性联合传播，不把不可运行目标当已存在 |
| `acl_resolution_v2` | 原25项逐项保留旧原因、当前创建者与剩余原因，所有 live ACL 标志仍 false |

77条外部记录按 kind 为16个精确函数记录、56个函数名记录、5个关系记录；同一目标可有多个消费者/阶段，不能相加当不同对象数。
精确目标、消费步骤、原 selector、解析置信度、缺失原因均在上述数组，不只保存汇总计数。
本次新增门禁后直接阻断118、传递牵连559、可运行6222；不把这些门禁误报成原100项已全部清零。
名称语法解析仍不是重载解析；不可绑定的动态范围保持阻断，缺前置不静默跳过。

## 原25项 ACL 创建前置逐项结算

本次创建前置解除20项、剩5项；不是20项真实 ACL 已通过：

- **provider 补集直接解除6项**：`a010:s0015/s0016/s0017/s0018/s0020/s0021`。
- **另14项是已选创建者错序/前置重新核验**，不归功于新provider正文：
  `a028:s0002/s0006`、`a105:s0021`、`a110:s0009/s0014/s0025`、`a114:s0008`、
  `a120:s0002/s0003`、`a123:s0003`、`a127:s0003`、`a132:s0005`、`a151:s0008/s0012`。

| 保留阻断 | 原因 |
| --- | --- |
| `a108:s0003` | 缺 `_read_brief_scalar_threshold_observations_v2(common_outcome_snapshots,bool)` 真实创建者 |
| `a132:s0004` | 缺 `dayu_ineligible_identity.uuid_generate_v5(uuid,text)` 扩展提供方 |
| `a042:s0003` | 缺 `dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,int8)` 创建者 |
| `a023:s0031` | `dayu_shadow_execution` function wildcard 未获封闭目录授权 |
| `a122:s0044` | `dayu_fill_control` function wildcard 未获封闭目录授权 |

不放宽 CREATOR_NOT_EARLIER、wildcard、角色、owner、grantor 或权限转移判据；创建者被阻断时消费者继续受牵连。
其它实现冲突、generated、extension、unparsed 仍按各自原因保留，不能因补入同包函数消失。

## 当前源码身份及根因修复留痕

提取器初版 SHA `404418fec45f06f25c9eee8b07d9b3d37ceca823bc205c9a42ba37a8eae5705a` 有两个真实盘点问题：

1. DO decoded body 被误判为存储正文；改用 native 顶层类别，DO 的 registry 探针立即建硬前驱，存储函数探针才可延后。
   该中间版 SHA 为 `ae94855f611710f65d691e2a6378507911ead0787eb5859f2ea3f912d64af0e7`。
2. INSERT 目标的列括号被词法兜底误当函数调用；现优先识别目标关系语境和 ONLY，保留 FROM/JOIN 真函数调用。
   最终30391字节，SHA `4f282feba1bf3b9845251f64c1aa9a9f715969185643b8fc69deb034477e4003`。

新图 `source_revision_notes` 同时保存三份身份与原因，没有刷新任何旧观察钉或改写 SQL。
最终提取器34项纯测试通过；两次修复均有独立只读复核，无开放 H/M/L（0/0/0）。
执行器旧源码钉 `93d594ed36ef5db6b4f276a28bdb9b207f42722e13ee7d1bbc92408cb9050d09` 为历史观察身份，
当前17948字节/SHA `e2bea2410d3edbb390a05b31372797fa09a2c4f1ff6595b42cb93b499923bd4f`。
必要变更是显式输入准备协议与 `DependencyClosedRun` 返回值，在同一真实 I 根构图，保存原异常及纠正外部前置归因；
不提供旧接口 wrapper，不更改底层 CREATE/ALTER/ACL 验后器，不用更新历史钉来掩盖当前源码变化。

## 实际运行：首错即停、完整回滚

唯一对应上述最终源码的日志为 `workspace/tmp/q60-provider-input-v2-accepted.log`。
更早 exploratory/final/sealed/postreview 日志是中间版本，不能代替本次证据。

| 项目 | 实测 |
| --- | --- |
| executed / passed / failed | **1372 / 1371 / 1** |
| not_run_blocked / not_run_tainted | **118 / 559** |
| not_run_after_stop | **4850** |
| eligible / 总执行单元 | 6222 / 6899 |
| 首错 | ordinal **1379**，`a015:p1363` |
| 对象 | `constraint:dayu_platform.assessment_calibration_metrics.ck_calibration_value_exact` |
| 原 SQLSTATE / 原消息 | **55000 / Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:ck_calibration_value_exact** |
| 根回滚 | `root_rollback_exact=true`，`retained_objects=0`，原 authority anchor 不变 |

1371个通过单元为1个真实 I 准入、87个表、1259个约束、24个GRANT；未执行函数/ALTER/递归组不借孤立测试冒充通过。
80项原pending词法兜底在图中仍标保守候选，实际到达/通过均0；46首错后未运行、11直接阻断、23受牵连。
新首错是创建后 CHECK 语义核验拒绝，不是缺对象；不改写源表达式、不放宽断言，也没有越过该首错继续执行。
本单元尚未判定该 CHECK 是真实误建还是规范化缺口，下一单元应对照原源与 PG16 实建定义再处理。

本次根前后完整目录 SHA 均为
`3e89db9079e490d5544acda9ca276682321af92c641347eb8a34602f2a1ba619`。
预算3600秒，本次执行器观察耗时394.42秒；不同新集群 OID 可以不同，不要求与历史集群摘要相同。

## 新产物与复跑

三份新 JSON 只从本次 stdout marker 取值、规范排序/缩进/ASCII转义封存，逐字节读回核对；未修改字段伪造运行结果。

| 新产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `formal-input-manifest-v2.json` | 2575393 | `592621e7747ea645caf534667ebaf825e4d59e7550d11b02b47250ed9f02a240` |
| `body-order-v3.json` | 39514112 | `242770bd55fe9594fe6eb7c0592ad7539c3756237936bdba5c80bc19e8d97ae7` |
| `install-order-v2.json` | 17748524 | `1ab92948fc04654f12dcdd4c4d6db037f553aad7797bc07dc3d748d02cc806a4` |
| `dependency-closed-run-v2.json` | 11249610 | `003389e82e0914b495a19cfc8b781fbf85aae5585a8555917d88fe4c1a00117f` |

```bash
source .venv/bin/activate
python -m utils.q60_provider_inputs_v2
python -m utils.build_q60_formal_inputs
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_provider_input_v2.py -q -s --timeout=3700
python -m pytest tests/cli/workspace_migrations -q
python -m pytest tests/cli/workspace_migrations/test_q60_provider_inputs_v2.py tests/cli/workspace_migrations/test_q60_reference_inventory.py tests/cli/workspace_migrations/test_q60_provider_order_v2.py tests/investment/test_architecture_boundaries.py -q
pyright utils/q60_provider_inputs_v2.py utils/q60_reference_inventory.py utils/q60_reference_baseline.py utils/q60_provider_order_v2.py utils/run_q60_dependency_closed.py tests/cli/workspace_migrations/test_q60_provider_inputs_v2.py tests/cli/workspace_migrations/test_q60_reference_inventory.py tests/cli/workspace_migrations/test_q60_provider_order_v2.py tests/cli/workspace_migrations/test_q60_dependency_closed_runtime.py tests/integration/investment/test_b0_q60_reference_baseline.py tests/integration/investment/test_b0_q60_provider_input_v2.py tests/integration/investment/test_b0_q60_dependency_closed.py
git diff --check
```

实际输出分别为输入20/20、旧14/14、补6/6；旧252 assets PASS；真实PG探针 **1 passed in 444.52s**；
完整CLI **657 passed, 1 skipped in 204.14s**；目标纯测试及架构 **379 passed in 7.77s**；diff-check exit0。
12个本片源码/测试文件目标 pyright：**0 errors, 0 warnings, 0 informations**。
真实 I 基线捕获独立文件另有 **2真实PG+276架构=278 passed in 13.83s**，不是把纯目录mock当真实准入证明。
探针PASS只证明首错、记账及回滚边界；不得据此把 installable/live ACL 或正式端到端改为通过。
