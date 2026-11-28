# 任务26：端点目录相等不能证明未替换历史

2026-11-26。**四点合起来不足以证明任务要求的“同根创建且期间从未替换或就地修改”，本次不实现 provenance 模块，不新增放行。** 关键反例已在本轮自建 PG16.14 容器复现：创建后在 SAVEPOINT 中 DROP/重建，再 ROLLBACK TO；消费端所见原 OID、十六目录全部行、原 pg_proc 的 xmin/ctid 和顶层 xid 均与创建记录相等，但替换确实发生过。图内边和创建步骤 passed 不会排除此历史。

必须区分：**这证明“无历史变化”的推论错误，不证明回滚后当前对象仍被污染，也不证明已有默认拒绝的分析器被攻破。** 回滚后原对象确实恢复；若要求仅为当前可信对象身份，可信创建快照加受控环境、完整语义闭包与锁可构成有用的证明组成部分。但任务明确不放宽“未替换历史”口径，不能把该较弱命题交付为原命题。没有因发现接口缺口就断言所有无扩展方案不可行。

## 四点逐条判断

| 点 | 当前代码与 PG16.14 结论 | 直接依据与限制 |
|---|---|---|
| 1 创建时进程内完整身份 | 有真实验后快照，但“每个执行 entry 已保存完整快照及根身份”不成立。 | `q60_function_post_create.verify_created_function` 返回 oid、owner、catalog_row（pg_proc 全行）、源 SHA 和 catalog；`q60_table_post_create.capture_table_catalog` 有完整依赖扩展。`run_q60_ordered_prefix._execute_and_record` 随即 `checked.pop("catalog")`，后像仅覆盖 `cursor[0]`，entry 留 handler 结果及后像摘要，不能误称所有 handler 都没 OID。局部 entries/completed/cursor 是真实执行器状态，但没有按对象版本保存的正文认证能力通道；`ObjectPredecessor` 仅地址/identity/receipt_sha256/installed，不含快照、根、运行和回滚生命周期。新消费者不能从历史 JSON 恢复“本运行私有创建记录”。 |
| 2 OID+完整行相同推出从未替换/修改 | **不成立；即使把完整行扩至十六目录和 pg_proc 系统列，仍有真实反例。** | 下述子事务替换回滚恢复原目录元组；就地 1→2→1 也恢复全部逻辑目录行。端点比较仅对当前状态给出结论。当前不同的 prosrc/probin、owner、ACL、proconfig 若确实全行比较可被检出，不能把它们说成漏比字段。 |
| 3 同根 xid | 能核同一数据库实例中的顶层 xid，不能证明执行序列连续且未发生子事务回滚。 | 冻结 `q60_body_pg_analysis._identity` 已核 INTRANS、backend_pid、pg_current_xact_id、PG160014。真实探针在 SAVEPOINT、DROP/重建和 ROLLBACK TO 前后 xid 一致。标识还须绑定数据库、物理连接/backend 和本运行私有状态；xid 字符串本身不认证来源，也不说明隔离级别/可见性。跨根、断连必须拒绝，不能仅接受自报环境。 |
| 4 图边和 passed | 是必要的独立条件，不补足第2点。 | `q60_order_runtime.execute_ordered_step` 在原锁、前驱、源 SHA、handler 成功后才 completed.add；失败整根回滚且 clear，现有根失败治理有意义。它没有保存每个对象版本的子事务生命周期。反例可把创建步骤设为已完成且消费者具有真实引用边；之后的临时替换/回滚不改变这两个主机事实。真实用户前驱还未接入冻结 calls/relational，所以本轮没有让伪造字典通过这些入口。 |

## 实库反例与所需条件

本轮仅建立 `q60-task26-provenance-20261126`，镜像 `postgres:16.14-bookworm`，server_version_num 实读 **160014**；network none、无端口发布、无宿主挂载。通过 `docker exec -i ... psql -X -v ON_ERROR_STOP` 的等效脚本配置执行；脚本首行设置 ON_ERROR_STOP。未连接项目数据库、未运行原49项 CREATE 或其前驱。

完整可复核 SQL 在 `workspace/tmp/q60-task26/counterexamples.sql`，原生输出在 `pg-counterexamples.txt`。十六目录为冻结 I0-2 同一集合：pg_namespace、pg_proc、pg_class、pg_attribute、pg_type、pg_depend、pg_shdepend、pg_roles、pg_auth_members、pg_policy、pg_rewrite、pg_constraint、pg_extension、pg_default_acl、pg_event_trigger、pg_language。各目录全部行转 jsonb、规范排序并整体保存，消费时用 **jsonb 全值相等**比较，不是仅比摘要；不读取密码。额外保存原函数含 xmin/ctid 的元组影像。

1. **替换后子事务回滚。** 在根中创建 `prov.f()`，保存完整目录、OID、根 xid 和物理行；SAVEPOINT 后 DROP 函数、用不同正文重建。中间读回 changed_oid=true、changed_source=true、same_root=true。ROLLBACK TO 后 all_16_catalogs_equal=true、same_oid=true、same_root=true、same_physical_tuple=true。所需权限只是本合成函数 owner 的正常 DDL 权限，以及能在登记与消费之间执行这些操作；不需 superuser 改系统目录、OID 回绕或扩展。若主机保证这类操作绝不发生，那是额外的连续执行约束，不能由端点相等推导出来。
2. **同 OID 就地改后恢复。** 原函数 CREATE OR REPLACE 为 SELECT 2，中间同 OID、正文不同；再恢复 SELECT 1。最终十六目录逻辑行、OID、根 xid 全相等，物理行比较为 false（ctid 改变）。因此给逻辑 pg_proc 全行增加 ctid 可以发现本例，却仍挡不住第1例；xmin 也不是通用 DDL 审计日志。
3. **创建本身在子事务回滚。** SAVEPOINT 内创建 `prov.g()`，取得 OID/xid；ROLLBACK TO 后对象缺失、根 xid 仍相等。目录复读确实能拒绝该情形，不能误报它可绕过完整存在性比较。主机 passed 仍必须随被撤销的登记失效，xid 一致不足以保留它。

三个合成场景全部得到预期观察；SQL 执行退出码0，最终根 ROLLBACK 后 prov schema 不存在。前两例展示历史不可由端点反演，第三例验证应保留的拒绝边界；不是新增 provenance verifier 的正/反测试验收。

## 其它指定攻击面

- **OID 复用：** 本轮不声称已实测 OID 计数回绕。正常 DROP/CREATE 通常产生不同 OID，OID 比较能检出；反例1通过回滚恢复原对象，完全无需 OID 复用。OID 不是创建世代号；它与目录当前全值相等仍不编码期间事件。仅以“32位可能复用”代替真实证据不够，本结论不依赖该猜测。
- **并发会话：** 本根新建且未提交的对象通常对其它会话不可见，不把任意并发替换它作为成立前提。本根自身/其可执行 DDL 路径即可产生反例。对已提交 F0/系统对象，另外还需证明锁与隔离级别、目录可见性及检查到分析间无竞态；主机迁移 advisory lock 只约束合作参与者，xid 相等不是 DDL 锁。未实测并发矩阵，不声称绕过现有锁。
- **全字段与语义闭包：** pg_proc 全行含 prosrc/probin/proconfig/prosecdef/proowner/proacl，但函数字符串 SQL 正文的后续名字查找不等于全部都有持久 pg_depend 边。pg_class/pg_type 全行也不包含 pg_attribute、pg_attrdef、pg_policy、pg_rewrite、pg_constraint、pg_index、pg_cast、pg_operator、角色成员与 namespace ACL 的全部语义；必须按对象种类及调用点补齐直接/传递绑定。十六目录快照是本次反例的更强比较面，也不被宣称覆盖所有 PG 语义和外部副作用。用户 callee 的来源可信不等于其正文/回调/返回 ABI 已获认证。
- **SECURITY DEFINER / search_path：** proconfig 或 owner/definer 标志本身改变时全 pg_proc 行比较会检出；未固定路径的调用方 GUC、同路径下候选集变化、schema 权限与实际执行角色仍可影响名字解析/权限/RLS，而不必改变被引用函数行。冻结分析器已核原环境、精确路径并拒绝未认证对象，不能将这个风险表述为现有入口已被绕过；本轮未削弱这些检查。需消费原 PG parse/rewrite 的具体 OID、列、权限/角色等，而不是仅核一个定义快照。

## 是否必须原生扩展

**不必据此裁定只能装扩展。** 原问题可用更强的主机机制处理：真实创建/验后生产点持有私有状态，所有 DDL、合法 OWNER/ACL 状态转移、SAVEPOINT/ROLLBACK/异常/根结束均受控并使登记按版本失效；引用前持有必要锁并重新核完整依赖与绑定环境。若保持“期间任何替换都拒绝”，回滚恢复原对象后登记也应失效，不能因当前相等就恢复 passed。这个机制必须保证事件无漏记、无法绕过，不能仅增加一份自报日志。

若威胁模型允许不受主机观察的任意 SQL/hook、恶意 superuser 或服务端二进制变化，主机事件账本自身也不足，需要更强的服务端约束/可信执行边界；扩展只有在确实覆盖并强制这些路径时才可能帮助，不是装上扩展就自动闭合。本轮没有证明该更强设计，也没有替 owner 接受新的信任假设。

在当前冻结边界下，即使把历史要求减弱为当前身份，单新增叶子消费者仍缺真实执行器生产点的注册/生命周期入口；`calls._user_environment/_routine` 只接受固定系统前驱，`relational.analyze_sql_body` 在 CREATE 前拒绝物理关系和非空前驱，I0-2 也拒绝用户前驱/类型。不修改冻结模块而删除前驱、猴子补丁或复制执行器都不能作为接线完成。按任务第3项停止，不创建 `utils/q60_body_provenance.py` 或两份条件测试，不改变默认拒绝。

## 49项重新静态结算

本轮重新调用现有只读 `_sql_sources()`，从 v6 not_run_after_stop_units 重放固定原文；49个唯一ID的 SHA 与 I0-2 表 **49/49 一致**。重新执行 I0-2 source_nodes 分区，并对23/14分别调用 calls/relational 的源节点门禁留存当前结果；没有执行原函数。明细见 `workspace/tmp/q60-task26/static-49.json`。结合当前 calls-report 和 relational-report 的逐项独立 ABI/调用/配置阻断，均没有获得新的完整证明。

| 互斥类别 | 总数 | 保留可通过 | 继续拒绝 | 本轮解锁 | 逐类依据 |
|---|---:|---:|---:|---:|---|
| 显式 JSONB 字面量 | 5 | 5 | 0 | 0 | 原SHA相同，保留 I0-2 已证闭域；本轮未重跑这5项实库。 |
| 首门禁 FuncCall | 23 | 0 | 23 | 0 | calls 用户前驱未认证；且各项仍有变参/多态/用户复合/运算符/返回/GUC等独立未证条件。 |
| 首门禁关系/重写/RLS或多语句 | 14 | 0 | 14 | 0 | relational 已有派生关系闭域不覆盖这些原文的调用、TABLE/复合、转换、聚合、额外GUC等；物理关系来源亦未闭合。 |
| A_Expr | 3 | 0 | 3 | 0 | 运算与返回证明未闭合；来源不能代替语义。 |
| InsertStmt | 1 | 0 | 1 | 0 | 非支持SQL语句。 |
| BooleanTest | 1 | 0 | 1 | 0 | 节点语义未闭合。 |
| 多列目标 | 1 | 0 | 1 | 0 | TABLE/多列返回与应用调用未证，不因关系闭域存在而获准。 |
| SubLink | 1 | 0 | 1 | 0 | relational 的 EXISTS 能力不补齐该原文的物理关系、USING、行比较/应用调用和配置。 |
| 合计 | **49** | **5** | **44** | **0** | 仅静态支持域结算；正式分派新增放行0。 |

逐ID当前摘要与静态结果如下；“保留可通过”沿用冻结语义证据，非本轮新实库通过。

| ID | 互斥类别 | 静态结算 | 当前原文 SHA256 |
|---|---|---|---|
| a073:s0004 | 关系 | 拒绝 | `0d9a29466315756ae8097017afb3ecd1deef663c6324ab38261c6311b3eec7fa` |
| a075:s0015 | InsertStmt | 拒绝 | `1a6c4dc921e423cba58dc9c13a1070833725a4baab8d790cacf0b0cc0a64401e` |
| a083:s0003 | JSONB | 保留可通过 | `189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb` |
| a085:s0001 | FuncCall | 拒绝 | `db4bdd31904d1f0be3e9c60561708e1d685262f11338aeb270294db2eec6bcab` |
| a086:s0003 | JSONB | 保留可通过 | `b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71` |
| a090:s0003 | 关系 | 拒绝 | `914712911b3e1cb2dde41c60e5550161113956e8d20019fc7f4e733acb16adcc` |
| a097:s0003 | JSONB | 保留可通过 | `dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130` |
| a101:s0002 | A_Expr | 拒绝 | `60d89ff874b3c777b1fdf53c2bcc24c06a19592214282063862828086c868185` |
| a105:s0003 | FuncCall | 拒绝 | `f2a04848a434eb69dce01bf628f22a0d14734f8e8965b1d9885811331b82d9b0` |
| a110:s0001 | JSONB | 保留可通过 | `7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e` |
| a113:s0003 | JSONB | 保留可通过 | `2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52` |
| a118:s0002 | 关系 | 拒绝 | `9b95079bbdd2c34f5d1a0b51c950a72bd88c03786a935a1c6dc5ec126fa55549` |
| a101:s0001 | FuncCall | 拒绝 | `9f4fb3aa01efe2e02abd82dc453d2aa2f14cc7ac19fd30733a709f087c54e6cc` |
| a102:s0001 | FuncCall | 拒绝 | `103c11e73754ac45e617578f62cb2da290e7ae384cd82eb96cf2044e1b06ba54` |
| a073:s0001 | FuncCall | 拒绝 | `fbc81812ba2befd24c40c71517ed9e0bccb8ce0f8957f7a7813028aa93ef3c61` |
| a027:s0002 | FuncCall | 拒绝 | `860da24169d4193c552acb7ad346b4baa2cde3878b1cfe21b280ab0f8e9045c1` |
| a068:s0011 | FuncCall | 拒绝 | `0d0182b1f22486cc9ffa72845d89d8dfb29fb93d23057114bdc91410ccd14efd` |
| a071:s0001 | 关系 | 拒绝 | `bba246a24728c2f432647f7546c0da8c38ceb147832838c6f63637760f53a4cc` |
| a072:s0005 | FuncCall | 拒绝 | `4c3019907955d6adefb2a8ff735fd4a0dc3b752aaf22f97a1ce86aac9cc42972` |
| a078:s0003 | FuncCall | 拒绝 | `38494ff6a95b568df48a6f8009d12d91eec9f91291f418854905c36de7ee89a5` |
| a105:s0005 | FuncCall | 拒绝 | `37416e71a905bae07bac732ed35e93620d82231a1e3d747b1756a0969cf7dbf2` |
| a106:s0001 | FuncCall | 拒绝 | `056bc96b8de5fe95228d79563abbbedb7c2eeb49605737a49a1c7256551daca4` |
| a112:s0011 | FuncCall | 拒绝 | `6915ac2a9767cf361e9ebe4f9c749076372f860d2c3694916a8626a6db049fd5` |
| a140:s0003 | FuncCall | 拒绝 | `e7554de535f9d5daa013445467070ab64041c7af1d3764910ad06c24777a723a` |
| a105:s0004 | FuncCall | 拒绝 | `9a4dffaa5e3e33784a126f5a20817a0d2ab871176b13399e15e2469d49410b5d` |
| a105:s0006 | BooleanTest | 拒绝 | `69f08251dd86e85accdbd0cfdc6444bb60f0edeed4b3577372784fca1453ffd9` |
| a132:s0025 | 关系 | 拒绝 | `27130df973f2714fc2d7aa644bfbe4b1d6ba980c37191cd4a158c0298926ba62` |
| a105:s0007 | 关系 | 拒绝 | `772186575b35b2085f3a537fe56c19a9af2d1226fb90e8df92cc318b8dfa4086` |
| a034:s0001 | 关系 | 拒绝 | `65f06350c787865914d1c95d8d61ea8051fb9d7b2e95e721d54105597a98a4fb` |
| a035:s0001 | 关系 | 拒绝 | `78bb88d017dbe91c1d16832a3a8cd684b13311d2a4dfb85a7c2f2b937763a0c9` |
| a041:s0005 | 关系 | 拒绝 | `69c1c6e56be1ffc96e449cb8db0c88e9b395b0761967842faa1ef520560fc8ba` |
| a044:s0003 | FuncCall | 拒绝 | `e14d0f108ae8ac746223370720fcf52137659a263acb0c019e650dedc063f187` |
| a047:s0001 | FuncCall | 拒绝 | `62b598df0fa2ba79ea9c3eba7b932dcdbe49320ea1066180d69f5781ff788c4d` |
| a047:s0002 | FuncCall | 拒绝 | `ca00fc8d82c3a205329cdd21c131398461e16bf52fbce693da430737bb996698` |
| a047:s0003 | FuncCall | 拒绝 | `b2563859adad6f784e64460e4680dabac6717f221fe74ace696fc11c07e2c1c0` |
| a047:s0004 | FuncCall | 拒绝 | `1a4b5682d7118fdb89d6b075267d95bbf5db99c631ed88de14159b14df296961` |
| a052:s0004 | 关系 | 拒绝 | `24c5009b0628365c232d668f479e8c4f1853429dc8121951c3ccb1ba5a372ae6` |
| a059:s0001 | FuncCall | 拒绝 | `137ad66d1afff2f88770e5b3459fc9cc9fbd9cdd6489f22d3ce7cb41a921281b` |
| a057:s0006 | 多列 | 拒绝 | `67099249b3bd1ea1ddb4ceef5ee2406c718cf0403795810428e4866b4fc150bb` |
| a059:s0002 | A_Expr | 拒绝 | `baf6bbf8f8173d3c6847f6e28e5eafe93d935dfcf5b650f2a12de723dfdbb415` |
| a053:s0001 | 关系 | 拒绝 | `d00ddefb0c5708a3241b099a78c3c54e8989adaba154fa7cd77d6130ac0b2df6` |
| a057:s0003 | 关系 | 拒绝 | `4e5b2634811fb83b3d5df4d15ff13d92a648c1f542a3bf09f4aa46e39c7a017a` |
| a059:s0004 | FuncCall | 拒绝 | `5ef35a2163420e4095d42fd9d2a369478f4ab8bb5ef4882170027c38b93cbfda` |
| a061:s0004 | 关系 | 拒绝 | `cdaf61685077f4f1f9a21d040ee7d779a872e043252edd0458a3df3b6f28a7b4` |
| a061:s0005 | A_Expr | 拒绝 | `e41ee8f16e8d7a9e6d8e70868207e6b34ae7b22c0f5477143e60c05ed02c191b` |
| a050:s0003 | 关系 | 拒绝 | `9c18618e1a30265d0f9ab383b14dee70f5e0c3909f3693d05587b6335daac2a3` |
| a123:s0011 | FuncCall | 拒绝 | `87226a634ea9d0c9973b401507c972d670dcd21e053a6228f7787ee04c036e66` |
| a123:s0013 | SubLink | 拒绝 | `5ba816f08e9a2df60d14423212ca90fcf6797ccf466a044024b4cc906565e802` |
| a127:s0009 | FuncCall | 拒绝 | `5b3b5f2cf5c6bb69c0b3e46745bef7b5da230ea0f2498731828f533acca6a5f7` |

## 验证、写集与限制

- 本轮真实 PG 合成场景 **3/3** 观察符合预期；pytest **0项运行**。没有实现新代码，按条件未新增两份测试；pyright **未运行**、覆盖率 **N/A**，不能写成0错误或100%。不存在可报告的新模块覆盖率分母。
- 只新增本报告及 `workspace/tmp/q60-task26/` 复核材料；已有文档均不改，包括 tests/README.md：本轮没有新增测试命令或改变既有支持域，且任务限制明确禁止修改已有文档。
- 保护文件摘要在调查期间采样并于收尾比对，结果见 `final-verification.json`；不是 Git 干净工作区声明，不触碰原有脏文件或其它会话写集。未暂存、提交或推送。
- 容器已 `docker rm -fv` 清理，身份/网络/挂载及清理回执在任务临时目录；未启动 v7、完整集，未改分派/audit/pins/runtime-obligations/固定SQL/F0/ACL/writers/v1–v6/q60_pl_* 或冻结正文模块。
- 未覆盖：OID回绕实测、并发DDL矩阵、真实执行器的事件完整性接线及各用户前驱语义证明。结论是指定四点不能证明严格历史命题，不是整个无扩展路线不可能，也不是可信前驱功能验收通过。
