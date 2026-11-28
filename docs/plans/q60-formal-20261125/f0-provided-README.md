# 真实 F0 已提供对象的定义核验与执行图投影

本单元修复固定输入与真实 0010/I 前沿之间的边界遗漏。历史输入只剥离 Q01 原 26 块，
这不意味着后续 F0 提供的全部对象都已从 Q60 候选剥离。原输入、F0 与封存 v4 字节均不修改。
当前规则不是“存在则跳过”，而是全源创建身份盘点、同原强准入根逐对象定义验真、再投影活动执行图。

## 全量盘点

`build_f0_provided_inventory(root, graph, policy)` 重读全部固定源与 selector，
6901 个原来源步骤中有 6899 个有 SQL 的父步骤；13 个生成父步骤重放为 39 个原动作，
合计 **6925 个原生 SQL 动作、4218 个结构创建记录、4207 个唯一 kind/name 身份**。
重算的创建记录与原图记录的多重集完全一致；ALTER OWNER 不算 CREATE，函数使用完整输入签名。

| 创建动作所属类别 | 原生创建动作数 | 与真实 I 基线身份交集 |
| --- | ---: | ---: |
| table | 110 | 0 |
| index | 126 | 1 |
| constraint / ADD CONSTRAINT | 2336 | 0 |
| trigger | 114 | 0 |
| policy | 146 | 0 |
| function（含生成物） | 778 | 0 |
| type | 6 | 0 |
| view | 6 | 0 |
| schema | 5 | 0 |
| 原标 unresolved 的实际 CREATE ROLE | 13 | 0 |

创建记录还含行类型、唯一键等结构别名，所以动作数、记录数、唯一身份数不是同一个指标。
30 个 DO 和 2 个扩展动作的执行内部创建语义未在本投影建模，保持原阻断；
“没有结构创建记录”不被解释为“没有隐藏 DDL”。盘点不执行 SQL，也不证明定义、权限或 authority。

当前完整交集清单只有一项：

| 步骤 | 对象 | 原 F0 创建来源 |
| --- | --- | --- |
| a015:p2443（v4 ordinal 2454） | index:dayu_platform.ix_q1_outcome_readback | `_f0_outcome_schema.py:47` 的 `_Q01_DDL[17]`，由 `_f0_upgrade_ddl.py:99` 进入原安装路径 |

完整 provenance 包含真实 `0010 → F0AlembicOperation.upgrade → apply_f0_upgrade_ddl → install_f0_outcome_schema → exec_driver_sql`
调用位置、五份源文件独立硬 pin、Python 字面量与解码 SQL 分开的 UTF-8 字节 selector、SHA 及原生 AST。
F0 模块为 12453 字节／`3064c5d55a26b2e5e6e624fd9fba0fbbcf0831d966d70bc33bdc9860bc07d204`，
字面量区间 `[5324,5686)`；SQL 区间 `[5327,5683)`，SQL SHA 为
`577ff5cb80b213941615b2cfb1b069b5f55e05938df3bdc499b68816e44d966f`。
P1 原选择器 `[1112516,1112937)`、SHA
`df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131` 保持不变。
不是每次采样当前文件再自签为真源；任何固定来源的一字节漂移均先拒绝。

## 实际定义验真

`verify_f0_provided_index(connection, witness, protected, source, provenance)` 仅在任何 Q60 安装 SQL 之前的原准入根调用。
它重新断言原迁移锁、真实 0010/I 与 M3 0009，并读取原 F0 强描述符及完整当前目录；
当前目录必须与独立原根前像一致。现有对象的存在性记录不充当目录定义或权限证明。

对唯一实际候选，除了原 P1/F0 源字节与原生语义匹配，还逐字段核对：

- 父表、namespace、OID、owner/ACL、索引完整 pg_class/pg_index/pg_attribute 及依赖投影。
- btree 方法及核心 handler；键为 tenant_id、job_run_id、correlation_id、reserved_host_run_id，实际 attnum 为 1/3/4/5。
- 前三键为 pg_catalog.uuid_ops，末键为 pg_catalog.text_ops；前三 collation 为零，末键为 pg_catalog.default；排序位均零。
- opclass/family 的 namespace、owner、输入/键类型、方法及 default 属性，collation 的实际目录行；不只比较 OID 向量。
- 非唯一、非主键、非 exclusion、NULLS NOT DISTINCT=false；无表达式或谓词、无额外 include/storage 项，valid/ready/live/immediate=true。

全部证据共同成立才返回 `f0_provided_verified`；源定义不一致、未知类别或不能证明的语义返回
`f0_definition_conflict` 并阻断。原 PG 查询错误不被当作等价，实际重复 CREATE 错误不被吞掉。
只有当前命中的索引有逐对象核验器；未来别的类别一旦相交但尚无独立核验器，也必须冲突阻断，不默认放行。

`prepare_f0_provided_inputs` 在同一强准入根先捕获完整保护面，构建原 provider 图、扫描候选、逐项现场验真，
再断言目录前后精确相等。事务 local search_path 临时设为 pg_catalog,pg_temp，成功恢复并读回；失败由原根回滚。
只读表示无持久或目录写入：原强准入仍有既有 authority/父表锁及临时 GUC，不冒称传递调用仅有 SELECT。
这不是安装器或新 authority 回执，不修改 F0、ACL、已固定 SQL 或原 writers。

## 活动图投影

`transform_f0_provided_order` 只消费上述受信本地同根结果，不把外部自签 JSON flags 当 authority。
状态、三项核验旗标、来源绑定、非空完整 expected/observed 相等与原问题列表共同控制是否排除。
旧 unresolved/implementation issue 不会因定义相等被清除，原子递归组不能部分移除。

已证明的创建步骤只从活动 steps/units 中移除；原源步骤、OID、完整核验记录保留在 `source_steps`、
`excluded_f0_provided` 与 `f0_provided_verification`。没有 DROP 基线对象，也不计成 P1 SQL 已执行。
所有 raw/policy/unit requires 对该步的引用都显式改指已严格核验的 F0 frontier，逐边留证并重算确定拓扑/SCC。
原 closure 的“成员集合等于活动 steps”及 completed 前驱硬条件不变。

当前现场准入准备的结果为 source6901／active6900、source units6899／active units6898，
活动单元分为 eligible6221／blocked118／tainted559；排除 1，定义冲突 0。
这些是验真后的调度分区，不是后续安装通过数。内存派生前图只标 logical source/sha、path=null、sealed_artifact=false，
不把其摘要冒充历史封存文件的摘要。

## 验证入口与实际输出

```bash
source .venv/bin/activate
python -m pytest tests/cli/workspace_migrations/test_q60_f0_provided_objects.py tests/cli/workspace_migrations/test_q60_f0_provided_catalog.py tests/cli/workspace_migrations/test_q60_f0_provided_order.py tests/investment/test_architecture_boundaries.py -q
python -m pytest tests/integration/investment/test_b0_q60_f0_provided.py -q -s
PGCONNECT_TIMEOUT=5 python -m pytest tests/integration/investment/test_b0_q60_provider_input_v2.py -q -s --timeout=3700
```

前两条实际为 `411 passed in 14.00s`、`4 passed in 158.10s`；后者包括完整只读事实正例、额外 sink 键的
`f0_definition_conflict` 且图不移除、原 CREATE 仍真实 `42P07`、主准入投影与路径/全根恢复。
删除/增加源键没有通过修改原 SQL 文件实现，只在负例内存中产生实际不同字节。
四例都恢复完整约定目录、核心摘要、TOAST/依赖/history/anchor，不宣称全部业务行或物理数据库字节。
完整 CLI 为 `1037 passed, 1 skipped in 219.05s`，目标 pyright 零错误；两条独立源码链复核 H/M/L=0/0/0，不代替实跑。
原生 CHECK 及历史 v4 结果另见 `native-check-README.md`；当前活动闭包探针仍首错停止、全根回滚，
`installable=false`、`live_acl_verified=false` 不因上述局部测试提高。

## F0-provided 活动闭包 v5 封存

`body-order-f0-provided-v1.json` 的磁盘输入为 65724138 字节，SHA-256
`c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680`。真实 PG16 探针输出
`1 passed in 2920.00s`；这表示首错记账与整根回滚断言通过，不表示安装通过。

`dependency-closed-run-v5.json` 为 82193094 字节，SHA-256
`5ec10de3bf14d1a9aa8d3dffbbea84ce504d00f9ed40da1e82ea3c02ef61cbef`；已去除中断半成品，
可被 Python 完整解析。实际记账为 passed 2527、failed 1、blocked 118、tainted 559、
not_run_after_stop 3693，`installable=false`、`live_acl_verified=false`。首错为 ordinal 2535 的
`a015:p2533`，对象 `index:dayu_platform.ix_quant_experiments_state`，SQLSTATE `0A000`，
原消息 `Q60_INDEX_SOURCE_UNSUPPORTED`。它不是“已存在对象”类错误，本轮没有补丁式绕过或继续执行。
根回滚精确，baseline/restored 目录 SHA-256 均为
`670a52bbd1116aa481fe8fc1ebeac235526988d9f17af10e6af7581eaabf6ff2`，保留对象为 0。

### v5 输入摘要可复算性

v5 实际执行顺序与磁盘 `body-order-f0-provided-v1.json` 一致：`execution_order`、`steps` 和
`execution_units` 均逐值相等，三者的独立 canonical SHA-256 分别为
`3af6d4824a7f9c24b820840c6d1d07c4f30c66b8b17b49733eb0d32188fbfe4d`、
`08d090be602ee21299cc8a43bc17c73564302b4553b0177f8ba5bdfd9863e294` 和
`4789a68dd841d5e7519bf36dcfdd48c9f10c7d73780b0732461dffe304f4bb6b`。

`body_order_sha256=1fe6416b...` 不是磁盘文件摘要，而是同根 F0 定义验真后的运行时派生图摘要。
它可从两份磁盘文件和 v5 基线摘要独立复算：在 `install-order-f0-provided-v1.json` 中将封存时的
`2179065634dc21e5138074db203de417916df69f5c544ea0e74722fef04f386d` 替换为 v5 的
`670a52bbd1116aa481fe8fc1ebeac235526988d9f17af10e6af7581eaabf6ff2`，按 `canonical_bytes`
得到 policy SHA `e752d80fb2ba93e18612e9e38b45a8498a80ab9ba27081a46a192eb2c46d1d7b`；
对磁盘 body-order 做相同替换并更新 `policy.sha256`，再按 `canonical_bytes` 得到
`1fe6416b59d392ec6e6ff555f9db009646bc0efb61b55cfee1b846a85ac1bcf8`，字节数仍为 65724138。
运行时图与磁盘图只有六处同根 baseline 值及由此派生的 `policy.sha256` 不同，调度内容未变。

v4、中断半成品和封存 v5 的 baseline 摘要不同，是因为每个探针都从新的 `--rm`
pinned PostgreSQL 16.14 容器安装 0008、0009 和真实 0010/I；完整目录投影包含本轮分配的 OID、
本轮随机 migration operation UUID 及真实 authority history，因此不要求跨容器字节摘要相等。
“约定基线相同”指同一逻辑准入：公开头精确为 `0010_agent_run_outcomes`、M3 头精确为
`0009_human_sessions`、authority history 为 PBFEI，并通过 F0 对象定义验真。每轮在执行前采集独立前像，
准备前后要求目录精确不变，执行后再要求本轮 restored SHA 等于本轮 baseline SHA。
v4 为 `f7a02266...=f7a02266...`，v5 为 `670a52bb...=670a52bb...`，均保留对象 0；
中断半成品的 `21790656...` 只说明它来自另一个新根，未封存文件不是恢复证据。

### 部分索引谓词能力缺口

v5 首错原文是三个普通 btree 列键，分别携带已支持的 opclass、collation、ASC 和
NULLS LAST；唯一未支持特性是尾部 `WHERE TRUE`，旧解析器因括号后还有 token 而拒绝为
`Q60_INDEX_OPTIONS_UNSUPPORTED`。这是解析/验后能力缺口，不是对象超出 Q60 范围，无需 owner 裁定。

v5 的 3693 个 after-stop 单元中有 115 个 index；其中 35 个含同类 `WHERE` 谓词，在旧解析器下
会同样失败，其余 80 个旧解析器已支持。连同已失败的 `WHERE TRUE` 共为 36 个部分索引源。
现在解析尾部谓词，使用父表真实列类型对源表达式与 `pg_get_expr(indpred,indrelid,false)`
做 PG16 原生结构比较；PG16 将 `WHERE TRUE` 规约为空 `indpred` 的单一形状被显式记账为等价。
谓词不等价返回 `55000/Q60_INDEX_PREDICATE_MISMATCH`，`INCLUDE` 等未实现选项仍返回原
`0A000/Q60_INDEX_SOURCE_UNSUPPORTED`，没有跳过、IF NOT EXISTS 或改写固定 SQL。
