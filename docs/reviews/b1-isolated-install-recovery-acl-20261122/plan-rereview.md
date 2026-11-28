# B1 隔离安装登记与恢复读取 R1 · 独立计划复审

审查时间由本机系统时钟取得：2026-11-22T09:05:13.893266+08:00。仅复核 B1-M1 窄修及其对原计划的影响。未修改原计划、产品、测试或原审查，没有导入/执行产品、PostgreSQL、VM、网络、provider 或任何资格实验。按总控指定路径写此新外部报告。

## 结论

**pass，开放 H/M/L = 0/0/0。B1-M1 已修复，R1 计划可交总控裁决并在接受冻结后 handoff 本片实施。** 复审通过不是实施或原生运行 GO；本审查不启动实施。后续只能按计划新增两个指定文件，在新隔离集群验证真实身份、登记/撤销、RC/RR与零业务写。

原审查 `qa/b1-isolated-install-recovery-acl-plan/planreview.md` SHA `4e529c8ec110bcb91a078e0012ccaa3e22f9fb4d398545ac922a764e4c482b87` 保留原字节。原标题最终状态映射：**B1-M1-未修复-[中]-新reader承诺保留原SQLSTATE，但所复用reconcile已改写锁错误 → B1-M1-已修复-[中]**。原历史fail不追写，本报告记录复审结论。

## 本次冻结对象

|文件|字节数|SHA-256|
|---|---:|---|
|plan.md|25312|55c9d93db87bd773704ee602e96cc2b3dd219a2eeaf8de8e865096fc744905d2|
|source-freeze.json|34743|57dc538600773a14e7e5ce2fe33bc7f36131235387f199c9eb2ef9716a07b696|
|fix.md|1942|77f6f3d105e8d03ad6842d432d74d53467ac77ca63dd8b86c731eba6c08681fe|

独立比对新旧计划 diff：除了R1状态/新freeze SHA，变化仅限原L42/L46的错误约定、新增异常精确映射表和原生超时/取消验证项。DDL候选、五表列与约束、管理链、两登录/owner/ACL、RC-RR权限范围、两新增文件允许集均未扩大。未要求修改原reconcile或复制原锁链。

source-freeze 中原12个Git源、10个直接文书和90项资产的集合及SHA与旧清单逐项相同，并从 `505c4338d25640d2d37efc399d8a510443992cd3` 原Git对象及实际文件重新复算一致；新添的三份旧审查/计划原件和七段带原行尾的字节见证也全部吻合。该核对是静态源与材料核对，不是已安装目录或运行证据。

## B1-M1 闭合核对

### 1. 异常归属已按真实函数边界分开

R1 L42、L49–58不再保证原reconcile内部的55P03能穿透到调用者。它明确原处理器已经给出的 `P0001/JOB_REPOSITORY_FAILURE` 必须保留，不能从中还原等待超时、死锁或数据损坏根因，不能把该包装失败误转为55000或42501。对已经删除的DETAIL/HINT也不重建。

B1自身ledger锁，以及原reconcile成功返回后B1发起的account/reservation/invocation锁，仍按实际PG诊断传播55P03、57014及其它事务错误；RR自身普通查询同样保留。原函数内部57014 query_canceled单列，按PL/pgSQL OTHERS的默认排除语义预期直接传播，与lock_timeout的55P03包装区别对待。实际是否符合当前装配会在本片原生矩阵中验证，不把本次静态判断替代运行结果。

### 2. 13个安全主消息完整且唯一地归类

从冻结 `_f0_correlation_v2_sql.py` 用标准库AST读取原reconcile SQL字面量，提取其P0001白名单；独立与计划表两组匹配，确认3+10=13，集合完全相同、无遗漏或重复。

- 只有 `JOB_NOT_FOUND`、`AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID`、`AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS` 精确映到55000/B1_SOURCE_INTEGRITY。
- 其余10条安全P0001保持原SQLSTATE与主消息，包括原函数因组织行计数异常也可能给出的 `AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH`。
- 原函数捕获23类后归为非法谱系，B1按实际收到的这条P0001映射；不能声称外层仍知道原23类。
- 原函数未保留的其它P0001已经归JOB_REPOSITORY_FAILURE；外层仅精确转换前三条，其余到达外层的异常原样抛出。

原函数正常返回后，B1自己的完整键筛选失败才按本片55000定义处理。没有将任意原错误归一成空记录或授权拒绝。

### 3. 验证矩阵已覆盖“同一锁错误、不同封装边界”

R1 L70指定同一真实recovery LOGIN和同一获准K，在各自新RC事务、独立blocker和第三连接的实际阻塞证据下分别验证：

|实际等待点|锁超时期望|
|---|---|
|B1 ledger行|原55P03|
|原reconcile内部Job行|P0001/JOB_REPOSITORY_FAILURE|
|原函数成功后account、reservation、invocation各行|各自原55P03|

57014另用statement_timeout组，禁用lock_timeout，覆盖内部Job、ledger与后续account，避免两类超时竞速。原生项保留服务器主消息，已包装项精确核固定安全消息。对原函数没有自然发出的白名单仅作实现映射静态核对，不伪造为原生触发结果。

每项要求零交付，失败事务显式rollback、释放blocker、另一连接证明锁可再取，并冷读原Q26–30及五表逻辑前后像相同。预期外结果保留原件，不重试替换。该矩阵能区分原错误归属，不再强迫实现者改原SQL来让理想断言通过。

## 其它审查视角和残余门槛

- **Architecture boundary**：R1仍只做隔离B1安装登记与恢复scope；reader只返登记与Q29实际两个字段，不返CONSUMED/UNCONSUMED/permit/Host proof。没有将原91B映射变成权限。
- **Best practice**：错误映射仅在原调用点精确匹配，原生阻塞/取消的实际SQLSTATE和资源清理单独取证；有效权限、真实LOGIN、RLS/default ACL、不同backend的验证范围保持。
- **Optimal solution**：显式继承冻结原函数比重写锁链更小、更易验证；没有为保55P03放大原function owner权限。
- **Overengineering**：只加窄诊断表与矩阵，不加新wrapper体系或一般化异常框架。
- **Overcoupling**：B1独立handoff不要求先完成A2、四写或PG外证据存储；本片通过也不能代替这些后续门。真实部署、目录/登录/权限、RC撤销栅栏、RR旧快照和新backend冷读仍由实施/独审/原生证据接受。

没有新增开放问题。实施若发现原PG前驱/实际ACL/镜像或登录设施不符合既定计划，应在具体证据处停下交总控裁决，不改冻结资产或扩权凑通过。原经济写、第二次Q29时钟及O44在Q15 CAS前的顺序继续不变。

下一步只由总控接受本R1计划和审查原件、冻结相应工作树/允许集，再决定实施与运行；本复审员在此停止。
