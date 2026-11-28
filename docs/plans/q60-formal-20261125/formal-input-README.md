# Q60 正式输入计划与只读抽取器

## 状态与本片边界

Gateflow-governed implementation sidecar；不担任 controller、不重启 Gateflow、不推进其它 gate。
动机成立：Q60 不能由三个建表语句或诊断父链冒充可部署的原证据链。
本片只固定已知输入并提供可运行验证，**`installable=false`、`execution_plan=null`、`partial_order_complete=false`**。
没有正式安装器、没有执行 SQL 输出、没有 PG 访问，也没有安装通过或 E2E 通过声明。

只新增以下四文件，不改已有 README、F0、M3、SQL、原 writer 或别人的未提交改动：

- `utils/build_q60_formal_inputs.py`：只读来源/选择器/纯派生验证。
- `formal-input-manifest.json`：冻结候选输入，不是 owner 签发的 F0 扩展发行清单。
- `tests/cli/workspace_migrations/test_q60_formal_inputs.py`：无数据库测试。
- 本 README：输入计划、验证和未闭合项的 durable implementation artifact。

前驱以本次 owner handoff 为准：真 F00010 通过原 protocol 安装；M3 已严格接纳真 I。
不沿用调查计划里这两项旧阻断。前驱安装、F0 扩展目录和 M3 归 controller；parent_read、O15 受控后继归另一 worker。
不替换原 lease/ARC/已有函数，不增改旧表 ACL，不改变现金、收益、风险、成本 writer。

## 已直接核验的输入

清单共 **252 份去重原件、188 个静态函数节点、3407 个 P1 原编号块**。
原 `closure-install-plan.md` 的基础/133条来源索引与原生 M3 fixture 安装调用链逐层读取，
包括多层模块别名、partial/monkeypatch 引用和 seed 中安装逻辑；不 import 或调用测试模块。
清单中每份源都有完整 SHA256/大小，每个函数/模块赋值、P1 块、已知截取片段都有精确字节选择器。
Python AST 列偏移按 UTF-8 字节处理，半开区间 `[start,end)`，行号一基；不规范化换行。

主要身份：

| 输入 | SHA256 |
| --- | --- |
| 原 P1，1412633字节 | `e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac` |
| 原395，3434331字节 | `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e` |
| 395主体，3433968字节 | `cbf2aa347d3e95a04d38e07468a8e69a6805557835e52a6efdc2729c00db11d1` |
| 当前输入清单 | `2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f` |

这不是正式运行目录身份或签发证明。原件位于邻目录的部分归档通过顶层符号链接指向外部盘；
验证器允许指定 archive root 的顶层归档链接，但拒绝 `..` 穿越和链接内再次逃逸。
可用 `--archive-root` 指向另一份同字节归档；正式发行仍须纳管真实字节，不依赖这台开发机。
不自动将并行写者的新字节收养为旧来源：任一 pin/选择器漂移均失败，交 controller 重新封存。

## 选择器与保留/剥离规则

### P1

原88张表及401条 FK 全数检查；保守候选是原87张新表，不再用68张结构闭包或84张词法集合裁剪。
3371个块保留为候选，不代表可直接安装；另有34个既有对象块、1个 role、1个 extension 不可直接执行：

- Q01 原26块（CREATE、键、FK、owner/RLS/policy/ACL）全部排除，由真实 F0 提供；其它新表指向真 Q01 的 FK保留。
- P1:3361–3364、3373–3376 是旧 Job/ARC 读取 GRANT，全部排除，不能用“新表资产”名义扩权。
- P1:1 不创建 F-owner；P1:2 的 `btree_gist` 需独立版本/对象准入，不用 `IF NOT EXISTS` 冒充核验。
- 每块保留原编号、kind、subject、字节区间和独立摘要；编号顺序只是来源顺序，不是安装计划。

### 原395、v6 与下游旧父表权限

395只截取首个 `CREATE FUNCTION ` 起至末尾 `COMMIT;` 前；不搬 BEGIN、E-role创建和两个原 schema USAGE grant。
原395全部函数主体和附属 DDL只作为候选，不修改任何原计算/写入语义。
v6 001–007 七份原件逐份核 SHA；007仍有临时 PUBLIC 收紧职责，不能漏掉或根事务外暴露中间态。

除 P1 的旧对象块外，已标记 **24 个 SQL 顶层语句区间**含旧父表 GRANT/POLICY：

| 原件 | 需要剥离的原语句序号（从1计） |
| --- | --- |
| v6 `007_grants.sql` | 1–14：organizations/users/api_tokens/user_roles/roles/role_permissions/permissions 的 GRANT＋POLICY |
| `buy-fill-t1-plan.sql` | 1：job_definitions |
| `buy-market-reference.sql` | 2：securities |
| `common-outcome-mark-grid.sql` | 9：securities |
| `staged-o15-buy-t1-confirmation.sql` | 24–29：job_runs/job_definitions/job_attempts/job_leases |
| `staged-o15-buy-t1-obligation.sql` | 7：job_definitions |

确切来源路径、SHA、区间和目标名见各 asset 的 `sql_review_spans`。
这里是保守词法识别；DO 内动态权限也标记整个顶层区间，不自动拆开重写，不以正则替代最终 PG 目录验收。
语句总数/完整词法清单摘要另列 `sql_unit_count`、`sql_inventory_sha256`。
所有类型定义、CREATE OR REPLACE、`_fixture_` 桥的区间也单列，未知语句仍是未审候选。
不通过删除整个安全片段后宣称执行闭包成立；失去的正式读取/锁语义必须由受控 parent_read 设计补齐。

`bootstrap.sql`、`parent-delta.sql`、`job-owner-access.sql` 及三个 synthetic-brief 会话文件共6份整件排除。
它们只保留身份，不作为正式候选执行片段。原生 M3 用 capture 替代 synthetic 会话末端的事实也保留在函数图中。

### 类型、Codecs、生成器和隐藏 DDL

- P1 全部真复合行类型先于395例程；保留真 Q01/ARC，不创建假父表。
- 原395标量 Codecs 与行类型先于 PRE_E；v6 001的三个复合类型先于002 Codecs、003授权、004请求、005执行、006 finalizer、007最小授权。
- fill-control schema/配置对象先于 recipe 的三个原 TYPE 和依赖函数；截取原009中间片段，不执行整009的临时安装分支。
- full34 两段只读定义分别从原固定函数起至其后 `DO $metadata_guard$` 前，摘要与原安装 helper一致。
- cost-set Codecs＋guard按原两段拼接固定；knowledge-cost genesis 也单独截取。原成本 ACL行筛选、trigger前两行的生成规则仍在 `native_model_cost_set.install_cost_set_guard` 的精确函数选择器中，**尚未完成正式资产的独立拆分/最终 ACL核验**。
- 11个 PRE_E＋2个 buy-fill 编码器纯派生并固定完整产出摘要、有序列、精确类型和可空性；11个PRE_E产出逐一与调查计划摘要一致。没有执行生成物；实际目录逐列核验仍为必须前置，不能用矩阵代替实库。
- `test_b0_ineligible_treatment_lines._seed` 内隐含安装 q010/q012/q013；`test_b0_common_outcome_publication._install_and_seed` 在业务seed中安装 qpop；`test_b0_native_sealed_outcome_views._install_literal_views` 安装真实封存视图及ACL。文件、函数和模块级来源常量均已固定，正式 schema不能因它们处于seed路径而漏装。

## 偏序与未闭合项

`partial_order` 固定已知必要边，`fixture_graph` 固定原调用证据；两者都不称为完整执行次序。
大阶段仍以调查计划第5节的原始来源次序逐项核对：P1→395→v6→fill/admission→O14/O15→outcome/cost/knowledge→
full34/calibration/held/portfolio/views→Q68 heads/guards/seal→external/pause/eligible/O45→P09 history/recovery→Q69→Q60发布/原ACK。
同阶段不允许任意交换，调用函数中夹杂的 seed/DML/事务边界不得照抄成正式安装。

本片不能清晰证明整条执行闭包，故保留以下精确缺口，由 controller 纳入后继切片：

1. **G01/G08**：函数重载、触发器和动态分派尚未形成完备生产执行图；测试桥、seed与DDL未完全拆分；静态图不会自动证明动态依赖完整。
2. **G02/G04**：上列24区间及P1旧父表GRANT需剥离后的实际读取/锁路径；另一worker负责parent_read和已获批O15后继，其原写块SHA必须独立锁定，不能在本片改写。
3. **G03**：原O44测试用CREATE→CREATE OR REPLACE转换，尚无本片可发布的受控后继/前后像资产；不得用测试替换法覆盖已有函数。
4. **G05/G06**：13编码器生产装配、实际列核验，cost ACL/trigger及视图/recipe/full34全部签名、owner、proconfig、prosrc、最终ACL及目录全集尚未完成；不靠纯SHA假称实库验收。
5. **G07/G09**：extension准入、发行打包、真实I扩展目录接入、安装器根事务及干净/重放/中段失败三项安装证据归controller，当前无证据。

这些是剩余实施/验证项，不是撤销owner批准；不得再用旧“不能改F0/M3不接纳真I”替代它们。

## 可运行验证

命令均在工作树根运行；没有 PG/安装副作用：

```sh
source .venv/bin/activate
python -m utils.build_q60_formal_inputs
python -m pytest tests/cli/workspace_migrations/test_q60_formal_inputs.py tests/investment/test_architecture_boundaries.py -q --tb=short
pyright utils/build_q60_formal_inputs.py tests/cli/workspace_migrations/test_q60_formal_inputs.py
```

默认只核验冻结pin和全部派生字段；`--print-manifest` 也先验证，不能自动刷新摘要掩盖漂移。
`source_pins` 是显式发行侧首次候选封存辅助函数，不在CLI校验路径调用；之后任何新封存都需controller独立review与发行身份。
独立manifest SHA由测试固定，不从清单内部生成信任。
utils按项目约定无覆盖率要求。本片测试手册职责/运行约定没有变化，因此不改共享 `tests/README.md`。

### 本片最终落盘验证

上述完整命令实际通过：`306 passed in 53.47s`（本片30项＋原架构276项）；
目标 pyright `0 errors, 0 warnings, 0 informations`；
只读 CLI 输出 `Q60_FORMAL_INPUTS: 252 assets PASS; installable=false; no database/install`；
`git diff --check` 无输出、退出0。
另以独立的逐行权限语句扫描重查所有候选 SQL，对旧父表 GRANT/POLICY 未发现遗漏于标记集合的行。
已知 pytest 的 asyncio fixture scope 弃用告警及配置文件优先级提示不是本片新增问题，未改共享配置。
没有运行 PG、诊断 bootstrap/parent-delta、install、正式 E2E；没有 stage/commit/push。
当前状态仅为 **sidecar implementation 输入验证完成，等待 controller review；正式执行闭包仍未完成**。
