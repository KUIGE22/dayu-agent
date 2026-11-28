# S4 固定行描述：任务31实现、测试与40项结算

2026-11-26。交付有限数据流、固定行目录/同型检查与 S1/S3 复用编排；**S4 完整语义尚未完成，通过0、拒绝40，正式新增放行0**。
16项原离线失败已全部在真实原始前驱描述上核对首错字段和同型操作，但原文字节的目录感知过程 AST 仍缺失。
本报告不把实库描述测试、语法解析、覆盖率或自定义测试图当成完整原函数验收。

## 同源依据与实现边界

已读 pl-semantics-spec §6、P0、B5、I1，以及执行期间新生成的 I2/S3 报告；CLAUDE.md 与指定只读模块均已检查。
动机成立：P0不能向离线PL解析器注入TupleDesc，原16项失败属于目录字段目标缺口，不能以投影或假类型修补。
本任务未修改这些只读模块，没有改分派、pin、默认拒绝，也未启动v7、完整安装、项目数据库或原业务正文。

- `q60_pl_dataflow`：变量状态与完整环境组成冻结有限域，合流取整环境集合并保留变量相关性；逐节点/状态对提升纯转移，工作队列求最小不动点。零轮路径、回边、不可达空集、未赋形RECORD分开；域外状态立即拒绝。没有SQL执行、值求值或触发器环境。CFG和声明键由能力层提供，内核不冒充源解析器。
- `q60_pl_row`：%ROWTYPE、关系背后的显式复合及列%TYPE经P0目录协议和body_contract的可信前驱协议消费。只允许I1真实执行器能力，同物理连接、后端/根身份、图消费者、已完成步骤和有效目录版本都检查；逐物理列核OID、typmod、collation、删除槽、NOT NULL以及真实reltype。自签协议或静态receipt不能获得权威。%TYPE不带列默认值/NOT NULL声明约束；合成PG探针实际允许局部行字段赋NULL。
- 整行赋值保留描述身份与typed-null；逐列检查已有描述和非删除字段；返回按物理顺序排除删除槽并核结果ABI。同型规则只检查形状，不伪造RHS绑定、PL转换链、域/值约束或I/O fallback。异型赋值/返回保持拒绝；带引号等未证明的类型文本形式保守拒绝。独立CREATE TYPE在本次测试中通过其真实pg_class背后关系登记；生产原图的type引用边与所有前驱闭包尚未据此放行。
- `q60_pl_routine_row`：直接调用S3编排，间接复用S1及表达式门禁，可传逐状态SQL/表达式请求与消费者。逐项原文解析与描述认证只增加证据，不授予接受；所有结果仍为0A000且returns.proved=false。已实现数据流内核尚无完整源声明/字段目标→CFG映射，不能把调用者手填图提交为生产证明。

## 实库测试证明了什么

16项（12项%ROWTYPE、4项显式复合）均从当前固定图选择器读取原始前驱DDL，经现有runtime/prefix和类型验后真实登记。
覆盖B5调查39项%ROWTYPE、7项显式复合两类的真实代表，包括a134:s0005的event_ordinal、a073:s0005的cash_root_sha256、a049:s0006的tenant_id。
没有构造同名占位表/类型：a049:s0006所需的两个复合前驱按原DDL创建；a122:s0032所需quant_artifacts及原唯一约束也按原DDL创建。
每例验证真实描述、%TYPE、整行/逐列/返回形状、同根身份、错误类型文本、无图边、物理列漂移和撤销；独立合成DO/pg_temp函数对拍真实PL字段、整行赋值和同型返回，未运行原函数正文。
测试用最小显式关系引用图验证消费能力，不冒充原函数完整生产依赖图。16项原离线解析仍全部失败，错误仍是原字段目标未知。

## 验证实数

- 最终回归：**209 passed / 0 failed / 0 skipped，17.57秒**；其中193项纯测试、16项自有PG测试。本任务新增45项；其余为P0/S1/S3相关回归。
- 定向7份Python文件pyright：**0 errors / 0 warnings / 0 informations**。
- 实际全仓pyright：**305 errors / 0 warnings / 0 informations**，1700份文件；本任务7份文件诊断0。未取得修改前全仓基线，故不宣称全仓零增量或全仓通过；未越界修改其他会话文件。
- 三模块语句覆盖率（内存Coverage API、data_file=None，没有生成覆盖率文件）：dataflow **64/64=100%**，row **77/77=100%**，routine_row **48/48=100%**；合计**189/189=100%**。不是分支覆盖率或语义完整性证明。
- 后端实读160014；容器只用自建q60-task31-*，network none，无端口发布/宿主挂载。finally删除自有容器/匿名卷；每例根回滚并核schema无残留。没有连接项目数据库。
- 既存pytest-asyncio fixture scope弃用提示仍在；本任务没有增加ignore或类型检查绕过。

## 文件清单

仅新增：

1. `utils/q60_pl_dataflow.py`
2. `utils/q60_pl_row.py`
3. `utils/q60_pl_routine_row.py`
4. `tests/cli/workspace_migrations/test_q60_pl_dataflow.py`
5. `tests/cli/workspace_migrations/test_q60_pl_row.py`
6. `tests/cli/workspace_migrations/test_q60_pl_routine_row.py`
7. `tests/integration/investment/test_b0_q60_pl_row.py`
8. 本报告 `docs/plans/q60-body-verifier-20261126/s4-report.md`

仅追加修改 `tests/README.md`，保留其他窗口已有内容。不暂存、提交或推送。

## 40项逐id静态结论

40/40原SHA一致，并独立经当前v6固定图的_unit_source重放核对40/40字节一致。
工作量标签来自任务19，仅用于复算，不写入生产分派。

原因缩写：M=完整源span/局部作用域/逐状态源到数据流映射未闭合；Q=PL语境SQL逐列目标映射及转换/返回证明未闭合；P=原函数完整图前驱闭包未在本轮认证（局部描述测试不替代）；C=原文目录感知过程AST仍缺。
M、Q、P各40项；C为16项，计数可重叠。24项离线原生语法成功也仍有独立M/Q缺口；不是仅缺前驱就拒绝。

| ID | 原文SHA256 | 原文解析 | 静态结论及原因 |
|---|---|---|---|
| `a086:s0013` | `cebd6c6b7fe7579b0503acab5aa8a1c17d4074812faf17aa71a425d69ec1ab3b` | 成功 | 拒绝：M、Q、P |
| `a097:s0013` | `c75b7f670f83e8fab77089575dedce535228c081c0165ede654f80821301c152` | 成功 | 拒绝：M、Q、P |
| `a134:s0006` | `3a8c389c1e1f8744a04e03f173f3f4393b5d1efa6e59856d02bd06c916e90b8c` | 成功 | 拒绝：M、Q、P |
| `a000:s1418` | `f526e3ec826d74aec79c72319ff4e6419bb550a0dd1f2e702ee1dca2fbacee0d` | 成功 | 拒绝：M、Q、P |
| `a088:s0012` | `fd47e539618a28d7d833451d522a8aaf59b26453db718ad38914c24abe3b1700` | 成功 | 拒绝：M、Q、P |
| `a000:s0048` | `cec3a0c2f7b958e2a3a215f48524f947b6f4cd83f0885aacc0ec6a7139b9847d` | 成功 | 拒绝：M、Q、P |
| `a134:s0005` | `0cbd9cbb0b72d9c0550c227d135397f0ae57a25f4eae9ff5e4d3f02dbff29c54` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a073:s0005` | `98c90ee1edfb07c3040ecc7243e7fe85e7ffda5e01762a1b5cc727b028ff9ba0` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a078:s0002` | `3afdde8332511b0760ca4dd1830b69e9e18ea33514f5d34fc949019a1cd6d53b` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a089:s0033` | `fd0e3b43b40556a4a8c97871f13682b8793dccd58e2e6cca9aca40bf6331ef65` | 成功 | 拒绝：M、Q、P |
| `a091:s0001` | `ff0923c026c09f262865f1a83758319bb63f70281e9b263b1a1bea02683174bb` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a112:s0019` | `f2c92914dc9888ee8cc9ac608e6dcdc988d5cd87587a3646b3aa7d3ef402e724` | 成功 | 拒绝：M、Q、P |
| `a068:s0014` | `cab91694f4db64048eac7fe79bce389ed98747b6afec84b2a785b08667815dc9` | 成功 | 拒绝：M、Q、P |
| `a101:s0004` | `55555b3fe59598b60313932e2f5425ec78cbc86cdce0f3f13f5b37c905ce3010` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a105:s0008` | `af955082910cb997e6fceb72031b444881d5980ca214eca712312f988abfd18d` | 成功 | 拒绝：M、Q、P |
| `a136:s0003` | `7e619671b3d1e9ea482af2b216290e0b904ec181fe7b240a3cd4e2b3865b0bd1` | 成功 | 拒绝：M、Q、P |
| `a073:s0003` | `4651bdb88364f0b630b300db6103391528cbe0e1f68ab0030144448302a5edeb` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a134:s0003` | `09d1f1460537ec9929c32ef1784dcd2ffd2f8cd61bd5e92bd610dfd9a8c70722` | 成功 | 拒绝：M、Q、P |
| `a134:s0004` | `abea24b89bc59033f208455e480494aadf16cbb862f5c37246eeb94ca460e308` | 成功 | 拒绝：M、Q、P |
| `a070:s0001` | `6b728fcee01a48f7966fd52ab6d3363e99d652097698341ffd62ed7e99f95e60` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a000:s1893` | `104a3051d9e5f514107fd8ee4d337f2b9523db803f6ccf8cb182108b36e06226` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a033:s0001` | `bce3c4081bf70318ee1d8310e39bbdba742462b99b2011bae4eaac7b3694b311` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a041:s0004` | `ff18b001cde8a766cc426302a2da63ca872ec138bd91316b0ef9684c82a3f4ef` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a049:s0006` | `cbca12a4fb87e3ba12fc683768a4064805f8e9c8d372132923561ec42ed497a7` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a055:s0001` | `3547b06c32d4c7db45108f425819c5c5c889f855e249625f1acf671806885d45` | 成功 | 拒绝：M、Q、P |
| `a121:s0002` | `b793232a2542535179e3c4995774f83acbd9efadc9e8d5feac1c50428f8e1a10` | 成功 | 拒绝：M、Q、P |
| `a047:s0006` | `6b173f0a9ee3dca3b95918db96b91fb123dbcb6b64401e11cb66188d4e81ff35` | 成功 | 拒绝：M、Q、P |
| `a047:s0008` | `7b08dc74885d139475edd086f3ef8842a111545bd5166243d18348cd31b3e06f` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a057:s0007` | `3ae725224c2c1fd8d072cadac236d6b245c624319ef367324efb99702ae0e901` | 成功 | 拒绝：M、Q、P |
| `a057:s0009` | `9dad99e2559e552b76ca5cce18621d2b067ef55c76d5f528abeaeafadd8b23a7` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a123:s0010` | `ffcf0b48859512940777e182b96672660ce1f6e26c7c3ba5a55f372366cca644` | 成功 | 拒绝：M、Q、P |
| `a122:s0032` | `8be701c957f265b38b6ebf4e38b35cee86244ed02de0b89e8204525ecd45f55a` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a122:s0033` | `845bc945372669cc0d7eecb7fb76e250017235af9d8aaab7afa3027b85353484` | 成功 | 拒绝：M、Q、P |
| `a122:s0035` | `9baf195750c89ccacdf74236f357f4fca23fd37e4d11bacb75056bfde86137ce` | 成功 | 拒绝：M、Q、P |
| `a127:s0013` | `b9762736efd10ebc968b72081dccfead69531bbba1c8f0cb301e21e2f982bd2e` | 目录字段目标失败 | 拒绝：M、Q、P、C |
| `a127:s0014` | `35b19f51da9098ea1612093d3e785cc28a34a307cce37bd523683f6882f26fb9` | 成功 | 拒绝：M、Q、P |
| `a135:s0001` | `8404244fd6a90fcbcd656530460ce6d813acca08c4dfacf1bd073449aaada2a7` | 成功 | 拒绝：M、Q、P |
| `a030:s0002` | `3b27b0f7579983b71725faabe1704b2e235e20361983f9f47e667a7c911375b9` | 成功 | 拒绝：M、Q、P |
| `a134:s0008` | `cc0f2dc68c683cc1a879794844d58171bc67fa16f6fe600837027997e1fd6dcf` | 成功 | 拒绝：M、Q、P |
| `a134:s0009` | `0b8e45761386464bf6934f219c89af7919fca592b5611ea671bab049c8790c79` | 目录字段目标失败 | 拒绝：M、Q、P、C |

## 未完成的验收义务

完整目录感知原文过程AST（16项）、所有过程节点精确span/声明归属、源到CFG/有限状态映射、生产PL参数与SQL语境等价桥、逐列转换/RETURN和异常边未闭合。
因此任务31的“40项完整语义处理”未全部实现；已交付的是上述基础能力、真实16项描述处理和逐项拒绝结算。未声称独立审查通过或H/M/L归零。
