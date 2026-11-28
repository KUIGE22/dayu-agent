# B1 隔离安装登记与恢复读 · 实施记录

**代码候选已冻结，待独立源码审查及隔离 PG16.14 验收。** 本片源码仅新增下列两件。实施者未执行 SQL、创建凭据、启动数据库、运行 pytest 或采集数据库覆盖率。

|冻结文件|字节|SHA-256|
|---|---:|---|
|docs/plans/shadow-execution-owner-20261114/staged-o20-b1-recovery-registration.sql|35740|`57f83129299a70fdab812bbc59bec40201440d958a2227ea66eac53eb9ca0d80`|
|tests/integration/investment/test_b0_staged_o20_b1_recovery_registration.py|62723|`2cd69d1cabed84ea6707a262306cee2b739b5715513ab06046d9f0e5e804c32b`|

工作树为 `codex/o16-b1-isolated-install-recovery-acl-20261122`，接受澄清后提交 `79ef9d1e8d0897b361927cd41da81b23df99877e`，tree `d4116c841f851206c0ae3ffaa05dbb09aa769919`。R1 计划 SHA-256 为 `55c9d93db87bd773704ee602e96cc2b3dd219a2eeaf8de8e865096fc744905d2`，计划独审为 `d59f0121a414bde066e49297d5a286083a1e7a94252e8da9fd61a042c1862d36`。前驱澄清为 `914ffba3c3fb03728067ca00c99f471f2d4335c688f2b47c7f95a50d18bdecfe`，澄清独审为 `fdd2c3ac177c486949e0d30af27ec2db54591b61634df199e00f3028f83e771b`。两项独审既有 H/M/L 均为 0/0/0。此次实现 GO 为 `f0e47953ce2f177a2478b09cc0af5e9a126b245ca8f03f7d32433af3d1acc8ba`。

## 实施内容

- 静态 SQL 在部署方的同一事务中预检原 issuer/encoder/reconcile、Q29/Q30、原父行锁策略及有效列权限。五张登记表提供单例、代链、一次终止、精确授权和永久撤销；含时间/长度/非零类型约束、不可变触发器、FORCE RLS、限定角色策略与列级锁权限。两个专用 LOGIN 初始口令为空。
- 两个恢复读体采用同一私有登记查询。已授权的 RC 调用先取 ledger 共享锁，在新语句中读取授权，通过原 reconcile 锁业务父行，再按发行原整组键锁 account、reservation 和 invocation，重核路由。RR READ ONLY 使用同一快照的普通查询。两者给出十列登记身份及 Q29 的 state、row_version。
- B1-M1 的代码处置位于 RC 原 reconcile 调用处。三个明确的来源诊断转换为 55000/B1_SOURCE_INTEGRITY；其余十个原白名单诊断、原已包装 JOB_REPOSITORY_FAILURE 及 query_canceled 沿原异常传播。B1 自己和后续三个业务锁的数据库超时按原分类。源审和真实锁竞争结果由各自负责人确认。
- 部署夹具使用真实安装者连接，分别核集群/数据库/安装者和 OID、实际双角色与权限，锁 ledger 后用下一条语句读代链/授权。合成清单生成无换行的确定性 UTF-8，部署动作保留当事务回读。增加 floor 时需要独立合成连续观察。真登录代码在专库内以私有驱动调用生成 SCRAM verifier，角色凭据封在不展开值的对象内；设密与连接失败只交付安全类别。原持原始 lease token 的创建/发行过程在专用调用边界内处理，拒绝时只提取错误类型、代码及源码位置。
- 原发行夹具使用真实 BOUND 与 ISSUED 行。B1 组件的实际前驱是原独占 bootstrap/395/v6 与原 O20 装配。运行时将把原数据库目录冷读、新目录冷读、授权清单和锁诊断分别落于本次测试专用目录。90 项归档源逐项验证在代码中单列，完整 O16/cohort 的 3 verify/87 apply 实测仍属后续独立装配。

## 已执行的静态验证

|检查|结果|
|---|---|
|原始身份|完整复算 12 份受检 Git 源与工作树、10 份原文书、90 项归档资产；均匹配 R1 source-freeze。|
|Python 静态与语法|Python AST 正常解析，模块中 12 个新测试函数；一项按两个方向参数化，预计产生 13 个测试项。尚未执行 pytest 收集。|
|Ruff|只格式化新测试模块，最终 `ruff check --no-cache` 退出 0。首次发现的 E741 局部变量已更名。|
|Pyright|专用环境 `/Users/wsk/workspace/dayu-agent/.venv/bin/pyright --pythonpath /Users/wsk/workspace/dayu-agent/.venv/bin/python` 检查新模块。最终原句柄 29414 退出 0，0 errors / 0 warnings / 0 informations。|
|SQL 静态结构|计数 2 个 LOGIN、5 张表、4 个函数、10 个 ENABLE ALWAYS 触发器、5 个 FORCE RLS。检查了拒写、两入口各一次私有授权调用、RC 一次原 reconcile、RR 无行锁或 reconcile、原 SQL 的三项映射与十项保留、Python 内 SQL SHA 与文件相等。此处没有服务器端 SQL 解析、函数编译或事件执行证据。|

## 待核证据

1. 独立源码审查员复核两件冻结代码，包括原权限形状、角色/默认 ACL 预检、RLS、SQL 行锁、事务范围、诊断边界、凭据封装和整个测试夹具。
2. 总控另行冻结真实递归前驱与测试工具并授权隔离 PG16.14 后，原生验证负责人实际安装、用不同 LOGIN/物理连接证明正负读、错误分类、账本零写、事务释放及目录一致。测试源码含首代/换代竞争、两种撤销顺序、RR 旧快照/新连接、同名不同 OID、跨库/跨租户、来源孤儿、安装中途回滚及原错误分组。收到异常时保留实际诊断。
3. 原 issuer/no-send 相关回归、真实运行耗时及覆盖、实际 cluster/DB/角色 OID、安装/登记回执和清理结果目前均待该执行门。全 O16/cohort 与 90 步装配、消费/外部证据/真实 A2 等后继目标由对应 owner 独立验收。
