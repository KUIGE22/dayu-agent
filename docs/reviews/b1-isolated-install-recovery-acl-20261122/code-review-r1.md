# B1 隔离安装登记与恢复 ACL · 独立源码审查 R1

## Findings

**要求修复；开放 H/M/L = 0/1/0。** 以下B1-C1为供总控裁决的源码finding。本切片尚未接受，未进入aggregate；未运行PostgreSQL、pytest、VM、网络或真实凭据。

### B1-C1-未修复-[中]-安装未检查新登录从既有 PUBLIC 表列授权获得的有效 DML 权限

- **入口/函数**：`staged-o20-b1-recovery-registration.sql` 的首个 `$install$` 与最后 `$isolation$`，经新测试 `_install` 从真实bootstrap连接在同一DDL事务执行。
- **文件(行号)**：SQL L56–74、L441–450；测试 `test_b0_staged_o20_b1_recovery_registration.py` L1156–1173。
- **输入场景**：在原受控O20已经真实发行、冷读完成后，B1安装前，隔离数据库意外存在 `GRANT UPDATE(state) ON dayu_platform.agent_research_invocations TO PUBLIC`。这是已有对象的列ACL漂移，不是global default ACL，不改变原function body、owner、guard、OID、成员关系或表级UPDATE授权。
- **实际分支**：首段仅核原function owner的SELECT和特定UPDATE列权限，及bootstrap/owner的global default ACL；原owner本来已有该列权限，新增PUBLIC列授权不会改变那些判定。原 `_assert_staged_o20_no_send_guards_v1` 只被核body SHA，没有实际执行它的有效权限查询。两个LOGIN随后创建，末段仅核它们的CONNECT/CREATE、schema CREATE、membership和可达volatile函数，完全未查已有表/列的有效DML。该PUBLIC授权不会改变这些查询，因而安装可以提交。
- **预期行为**：接受计划L15/L51要求两个新LOGIN无基表DML权限、存在非预期跨身份有效权限时安装拒绝；不能把原表权限改掉凑通过。
- **实际行为**：两新LOGIN从PUBLIC获得Q29.state的UPDATE有效权限；`has_column_privilege(new_oid,q29_oid,'state','UPDATE')`按该真实授权为真。现有RLS/guard可能仍阻止实写，本finding不声称已经成功越过它们；权限合同本身已经不满足，安装却未拒绝。测试当前只检查正常安装后Q29 DML被拒，安装负例只有角色冲突、global default ACL和guard禁用，未构造这一已有PUBLIC列授权。
- **直接证据**：SQL L56–70仅以 `owner_id` 为参数检查原表权限；L71–74仅查询pg_default_acl。L30–34只pin原assert函数prosrc，全文没有调用该assert执行其实际ACL检查。L441–450对两新role没有pg_class/pg_attribute的有效DML探测。原no-send assert的源码L39–51明确使用 `has_any_column_privilege`/`has_table_privilege` 核实际actor，说明函数字节存在和已执行安全检查不同。测试L1164–1168的三个setup不覆盖既有关系ACL漂移。
- **影响**：部署得到一个表面上“最小权限”的新LOGIN，但实际角色权限超出本片合同；下游目录/角色证明不能据该安装结果声明零基表DML权限。误授既有权限没有按计划fail-closed。
- **建议改法与验证点**：在创建两新role后的同一安装事务，用它们的真实OID检查所承诺受保护业务关系的有效表/列DML（不能只看显式relacl或原owner，也不能忽略PUBLIC/继承）。至少覆盖B1读链及原Q29/ARC/Q30所保护的表/列，发现即以固定安装拒绝回滚全部新对象，原ACL保持不动。新增一条原发行成功之后误授PUBLIC现有列权限的独立安装负例，断言安装拒绝和两role/schema全部回滚，分别记录有效权限真值与原guard未变；没有放宽RLS、改395或扩大owner权限的理由。其余敏感/DDL/函数权限继续按既定最小权限规则核，不把权限检查简化为“RLS眼下挡住即可”。
- **修复风险（低/中/高）**：低至中。仅补本片安装权限门与对应负例，不能顺带REVOKE旧对象权限或重写原保护。
- **严重程度（低/中/高/严重）**：中。

## Scope 与身份

- Mode：current changes；selected base为本单已接受前驱澄清提交 `79ef9d1e8d0897b361927cd41da81b23df99877e`，tree `d4116c841f851206c0ae3ffaa05dbb09aa769919`，不是全仓/main审查。
- Branch：`codex/o16-b1-isolated-install-recovery-acl-20261122`。审查开始时dirty恰为两新代码文件和implementation.md，本报告是唯一由审查员新增的工作树文件。
- 审查时间取本机系统时钟：2026-11-22T09:36:59.831819+08:00。
- Included：完整SQL安装/DDL/四函数/ACL及完整新integration模块；其触达的冻结issuer/no-send/reconcile/父表锁权限和原真实fixture链；已接受R1 plan及前驱澄清。
- Excluded：完整O16/90步原生共装、Host A2、独立Host原件存储、consumer四写、provider/C1/Q32、最终同批业务运行，均未由本片或本审查证明。没有进入aggregate或对外动作。
- Parallel review coverage：无。未委派任务。

## 冻结输入与验证边界

|文件|字节|SHA-256|
|---|---:|---|
|staged-o20-b1-recovery-registration.sql|35740|57f83129299a70fdab812bbc59bec40201440d958a2227ea66eac53eb9ca0d80|
|test_b0_staged_o20_b1_recovery_registration.py|62723|2cd69d1cabed84ea6707a262306cee2b739b5715513ab06046d9f0e5e804c32b|
|implementation.md|5378|bca80cb73dd63440422254125af97b732dec19c2f77e4e90b9a2dcfbb4600e31|

三项字节及SHA独立复算一致，审查结束前再核无漂移。R1 plan `55c9d93d…`、计划复审`d59f0121…`、前驱澄清`914ffba3…`和澄清复审`fdd2c3ac…`均由本单已接受文书读取。SQL内六个prosrc pin（issuer、三encoder、reconcile、原assert）独立从原SQL dollar body/AST字符串提取复算一致；不是实际pg_proc编译后取证。

实施者记录Ruff/Pyright为零。本审查没有执行它们或pytest收集。静态有12个test函数、一项双方向参数化，预计13项；不能写成13项已通过。SQL尚无服务器语法/函数编译和实际权限矩阵结果，本报告不提供runtime PASS或安装GO。

## 实际走读的主链与对抗路径

### 安装、RLS与权限归属

新SQL限定真实bootstrap/same session、RC可写/origin、PG16.14、无temp、原owner/成员/issuer/encoder/guard/锁策略，对两固定role和schema采用已存在即拒，未用IF NOT EXISTS收养。两role初始PASSWORD NULL，schema/table/trigger归bootstrap，reader/helper归原NOLOGINowner。五表PK/UQ/复合FK和NULLS NOT DISTINCT首代链、ALWAYS拒改/拒truncate、FORCE RLS和tenant策略与计划对应；新owner仅获SELECT及ledger singleton列UPDATE作为行锁权限，WITH CHECK(false)和不可变触发器仍拒真实更新。私有helper无reader直接EXECUTE，reader只获两个外层入口，relay不获schemaUSAGE。既有PUBLIC表列权限这一层未闭合，见B1-C1。

### RC、RR、错误与撤销

两reader先核强类型边界、真实session_user/role形状、current_user definer、origin/no-temp/role none及tenant，再核事务模式。RC先锁匹配ledger FOR SHARE，新语句读精确job scope与撤销状态，然后原reconcile锁完整父链，再account/reservation/invocation按原整组键取锁并比较初始route；只返回十个登记字段及Q29 state/row_version，不返回原lease token、其digest或消费结论。RR STABLE只做同快照普通SELECT，不调用reconcile或取tuple锁，旧grant快照的范围与新连接冷读有相应测试。

原reconcile调用处只精确转换三条P0001完整性消息；其余安全消息/已包装JOB_REPOSITORY_FAILURE原样RAISE，57014未被catch。外层只捕no_data_found/too_many_rows归55000；B1自身55P03与57014可原样传播。未发现为了保原SQLSTATE改原reconcile、扩大原表权限或重造锁链的行为。实际服务器错误分类仍待后续真锁矩阵。

### 控制面与代链

控制面仅在新测试私有部署函数，取真实cluster/DB/安装者及role目录，不给新login管理RPC。非秘密合成manifest明示B1 fixture。ledger FOR UPDATE后新语句核真实身份及唯一尾，再first/next/enroll/end/scope/revoke；相同floor核head，增长需要另份明确合成连续观察，CONTINUITY_LOST和重复/越代拒。源代结束仍可历史读，永久scope revoke不复开，同tenant另job独立。各控制事务的部署超管是明确的信任根，未冒称真实HostA1。

### 凭据及真实fixture

SCRAM处理只在原生GO后的驱动作用域运行；Credential对象不展开repr，连接URL不含新密码，libpq参数不进argv。设置密码前关闭相关session日志，verifier仅经原生驱动SQL参数/字面生成进入服务器，异常在受控边界提取安全SQLSTATE后从异常处理器外抛固定错误；保留的encrypted变量被清空。原持raw Job lease的发行栈在 `_prepare_issuance` 内收敛为非秘密Observation，异常只携类型/源码位置/SQLSTATE，不向外返回旧claim。此为静态走查，真实日志和认证失败路径仍待执行。

原fixture按baseline→原predecessors→seed BOUND→issuer→真实app发行/冷读，再B1DDL。原90只作逐件字节保护，没有伪称完整90共装、A2或四写。测试的orphan授权由安装者明确合成，未把它当真实业务来源；肯定与否定期望来自独立发行Observation及固定部署清单，没有从reader结果复制expected。

### 测试覆盖的可信范围

测试源码覆盖正常RC/RR、同tenant另job/外tenant/键差异/事务模式/role/temp拒、有效新对象权限及immutable trigger、代链失败原子性、终止后历史读、scope撤销与RR旧快照/新backend、first/next两个实际竞争及两种撤销锁序、ledger/原内部Job/后续三锁超时与独立取消、错OID重建、拒绝先于业务锁及缺父区分。线程发布真实PID并由第三backend用pg_blocking_pids确认实际等待，失败事务rollback后另连接NOWAIT取锁及逻辑前后像核零写。安装中途故障用显式事件触发器注入，仅存在于其隔离回滚事务。未见测试放宽原保护以谋求通过；它缺少B1-C1所述现有PUBLIC列误授的安装负例。

## 项目指令与架构

已读AGENTS。主改动为两新增隔离文件，没有反向业务依赖、公用API/迁移编号/兼容收养逻辑。类型边界、中文说明、无Any/object逃逸及原schema/guard不变均在本scope内核对。新凭据creator闭包仅把私有Credential保留在驱动作用域，未扩大产品接口；不以此作低价值风格finding。

## Open Questions

无额外需要用户作架构决定的问题。B1-C1需总控裁决后修复，再独立复审；本审查不替总控授予数据库执行。

## Residual Risk

原生PG16.14安装、实际pg_proc/config/ACL/RLS/登录、SCRAM和服务器日志、并发锁/取消/rollback释放、原issuer/no-send回归、覆盖率和自有集群清理均未执行，owner为本单后续原生验收负责人。环境或既有权限条件不满足时应保留失败，不重试覆盖、不关guard或扩权。原经济写和O44→Q15顺序不受本单改动；完整O16/cohort、A2、独立原件、四写、provider和人工决策闭环继续由各自后续单元负责。
