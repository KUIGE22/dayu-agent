# B1 隔离安装登记与恢复读取 · 独立计划审查

审查时间取本机系统时钟：2026-11-22T09:01:43.975037+08:00。目标 plan.md，21546 B，SHA-256 `5b8554d53b4389332b94cc89d61caecc72b5bc9b56647a52ab6d3e716a793408`；source-freeze.json，31849 B，SHA-256 `0ba03014378882c18d00bdf5c51a39788768517e7f82cdae86315abef37790b2`。按总控指定路径写入外部 QA 审查原件。未修改计划、产品、测试或其它候选；未导入或执行产品、数据库、VM、网络、provider 或任何资格程序。

## 结论

**fail；开放 H/M/L = 0/1/0，当前不能handoff实施。** B1-M1 是供总控裁决的 accepted-candidate：原 reconcile 的安全异常包装与新计划承诺的 SQLSTATE 保留冲突。修正文档的精确错误继承/映射和对应原生测试期望即可，不需要修改原函数或增加通用锁框架。

除该项外，B1 的范围、完整候选列、权限分离、管理动作与两个读取入口已有足够明确的实施边界。没有因尚未实现真实A2、PG外原件存储、四写consumer、provider/C1/Q32而另造重复finding。这些是计划正确排除的后续单元，不能以B1通过替代。

## 核对的实物与关键假设

1. 使用实际 Git 对象 `505c4338d25640d2d37efc399d8a510443992cd3`，tree `309c1b52e785b89d3658618bfee4c977e405ca78`。独立复算 source-freeze 中12个Git源、10个直接文档和90项原始资产的SHA，全部吻合；主设计仍为6feb0ec2…，没有采用未提交恢复读候选或改写冻结原件。
2. 唯一允许新增的SQL资产和integration测试均有完整路径，安装不进入原90、Alembic、公用API或正常app/runtime。安装只接受专用新PG16.14合成cluster，roles/schema已存在即拒，所有新DDL与role/ACL在一个事务；同键重试不收养旧身份，也不产生第二份状态。
3. LOGIN通过真实认证建立，不用superuser SET ROLE充正例。两新角色无继承/成员/超管/DDL/DML权，relay在本片只有CONNECT，没有schemaUSAGE或业务入口。session_user/OID、DB身份、声明tenant、实际登记共同决定授权；current_user仅证明函数owner。复制GUC、同名不同OID或普通app身份均不足。
4. 五张新表的列、PK/UQ/FK、first/next代链、终止、永久scope撤销已固定。不可变trigger和FORCE RLS围住运行时身份；安装superuser仍是明确的信任根，不假称无法绕过它。source_admission结束不自动撤销历史授权，scope撤销不影响另一job；CONTINUITY_LOST封死同ledger下一代。登记中明确是合成B1资料，永不晋升A1准入。
5. 控制面只用原安装连接，先取ledger FOR UPDATE再用下一RC语句快照核链及授权；reader用FOR SHARE使revoke/replace的线性顺序可验。管理动作不反向抢业务锁，初代与next并发有同一互斥点和UQ。没有将仅有数字floor/head当真实连续性。
6. 私有STABLE读取体只有definer owner可调用，reader只得到两个精确外层EXECUTE。新schema/五表owner为bootstrap，function owner只获SELECT及ledger的UPDATE(singleton)锁权限，false写检查和不可变trigger仍拒真实更新。原 `_f0_parent_security.py:20–40` 已有列级UPDATE配锁策略的项目做法；新计划不要求放大原业务表权限。
7. RC沿原reconcile的组织→Job→current/history attempts→leases→ARC固定锁序，随后沿原issuer的account/reservation/invocation整组键与锁序。通过静态AST只读提取该原SQL，确认函数包含5组FOR UPDATE、1组组织KEY SHARE，原body无INSERT/UPDATE/DELETE/TRUNCATE业务语句；因此调用它本身不违反本片零DML要求。其异常包装另见B1-M1，不能由“无DML”推定诊断分类相同。
8. RR入口为新backend RR READ ONLY，私有授权join和Q29/ARC/account/reservation在同一快照普通SELECT，不调带锁reconcile。旧RR可继续看到撤销前grant，计划明确它不表示当前权限；撤销后冷证必须新连接/新快照。没有自动降低隔离级别或从RR获取许可。
9. 两reader只返回登记与Q29实际state/row_version，不宣称CONSUMED/UNCONSUMED，不返回token、Host proof或可派发对象。91Bwriter映射的采纳只是数据语义，在本片并未被装成权限。

## Findings

### B1-M1-未修复-[中]-新reader承诺保留原SQLSTATE，但所复用reconcile已改写锁错误

- **位置**：plan.md L42的错误ABI、L46的原reconcile调用、L57–58的锁/错误验证矩阵。
- **问题类型**：契约冲突 / failure handling / 不可直接实施 / 测试期望缺口。
- **当前写法**：L42无条件要求“SQLSTATE 55P03/57014和数据库事务错误保留”；L46又指定调用原 `reconcile_agent_run_correlation_v2` 完成组织、Job、attempt、lease及ARC锁，禁止修改或放大原表权限。已授权但原业务缺父/不唯一还统一声明55000/B1_SOURCE_INTEGRITY，没有说明如何对原函数有限安全诊断分组。
- **反例/失败场景**：授权reader已持ledger FOR SHARE，另一个物理backend锁住其Job（或原reconcile中的任一attempt/lease/ARC行）。该reader在原函数内部遇`lock_timeout`，原PG锁错误是55P03。原函数自己的`EXCEPTION WHEN OTHERS`先捕获并抛P0001/JOB_REPOSITORY_FAILURE，新外层即使完全不catch也看不到原55P03。若新外层为统一源缺损而将全部P0001变成B1_SOURCE_INTEGRITY，则会把原资源/锁失败误当持久来源损坏。原函数内部40P01等被同一分支包装时也不能由外层恢复原SQLSTATE。57014 query_canceled属于PL/pgSQL OTHERS默认排除情形，不应与55P03混为一个“都被包装”的判断。
- **为什么有问题**：指定的调用路径无法实现承诺的异常ABI。实施者将被迫改冻结原reconcile、复制整个原锁查询、猜测P0001的底层原因，或让验收错误地要求55P03而反复失败。它们都不是本片获准的最小变更。
- **直接证据**：冻结 `_f0_correlation_v2_sql.py:1626–1632` 定义该VOLATILE SECURITY DEFINER函数；`:1671–1753`获取上述原锁。`:1943–1951`中，OTHERS读取RETURNED_SQLSTATE/MESSAGE_TEXT，P0001有限白名单原样返回、23类变为P0001/AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID，其它一律P0001/JOB_REPOSITORY_FAILURE。55P03未在其保留分支。plan L46不是“参照其顺序独立写锁查询”，而是要求按该原函数实际路径取锁；L9/L60又限制只新增两文件及原guard不变。
- **影响**：错误类别不能按计划被观察，锁/超时可误归完整性失败；实现和测试缺少一致预期，或诱导跨允许集修改原事务核心。
- **建议改法和验证点**：最窄修订是明确继承原函数已经给出的安全诊断，不从包装后的P0001反推底层锁原因。把原reconcile调用与B1自身ledger/account/reservation/invocation锁区分：后者的原55P03/57014按计划透传；原函数的JOB_REPOSITORY_FAILURE保留为该已包装类别并零返回。对其确实代表缺父/非法谱系的有限P0001消息逐个冻结到B1_SOURCE_INTEGRITY的映射，未列安全诊断原样保留或明定拒绝，不能catch-all成42501或55000。测试至少分别实际阻塞ledger、原reconcile内部Job/attempt之一、后续account/reservation/invocation之一，用同一真实LOGIN观察各自准确SQLSTATE/message、原业务和五表零写、锁/事务失败清理；57014独立验证，不为得到另一个错误码重试。原reconcile body/权限不变，无需新增通用锁owner或改原经济guard。
- **修复风险（低/中/高）**：低。只修计划的错误合同、映射和验证矩阵；现有原件不动。
- **严重程度（低/中/高/严重）**：中。

## 五个审查视角

- **Architecture boundary**：B1是隔离登记/恢复scope，不是Host证据writer或消费授权。真实session_user与current_user各自用途明确，私有helper没有暴露给reader。没有从投资PG伪造独立Host来源。
- **Best practice**：同事务DDL回滚、实际目录/有效权限而非仅显式ACL、登录级正负矩阵、锁阻塞实际证据、RC新语句与RR旧快照分列均有针对性。B1-M1要求测试继承真实错误路径，而非只断言理想诊断。
- **Optimal solution**：现有reconcile能复用原锁和完整谱系检查；为修B1-M1重造查询或放宽原guard并非最小方案，显式继承诊断更合适。
- **Overengineering**：两个读取入口体现不同事务保证，五个只追加关系对应登记/代链/终止/grant/revoke，没有额外通用框架。无需在本片提前实现外部证据存储或签名体系。
- **Overcoupling**：B1可单独完成真实安装与否定矩阵，不以未来A2/四写未ready阻塞计划本身；其结果也不得向后续链外推。唯一未闭合点是本片自身错误ABI。

## Open questions与残余风险

|事项|当前判断及后续owner|
|---|---|
|原生权限能力|代码实施后，安装owner需用指定PG16.14本地镜像真实验证角色/默认权限、FORCE RLS、函数owner/ACL和列级锁权限。若原前驱权限不足或出现可从PUBLIC到达的原writer，停止并报告；不修改既有ACL凑通过。|
|控制面信任根|本片bootstrap超管可管理登记，也可故意绕过触发器；计划明确这点。metadata只能标为B1合成，不允许拿fixture DTO或bootstrap权限证明A1准入。|
|请求与清单|SQL五个强类型入参和canonical部署JSON的字段/表示已给出。实施需严格拒null/零UUID/非法bytea/版本；不让bool代整数，不引入额外payload或动态SQL。|
|幂等与安装冲突|计划选的是拒绝收养/覆盖的单次安装。相同安装或scope重试应保持原件不变并明确报告已存在/冲突，不因幂等一词扩成隐式升级器。|
|业务状态边界|返回Q29state/row_version不等于已核完整消费；未来消费、独立证据存储、A2及C1/Q32仍由对应owner和单元验收。|
|测试设施/资格|现存镜像、真实SCRAM登录或原前驱不具备时留下具体缺证；不假登录、不替代原已停止peer资格工作。|

## 下一门槛

先由总控裁决B1-M1，另存原计划的窄修订，独立复审错误继承/映射与原生矩阵一致后，才可生成可handoff版本及实施GO。当前不授权实施、不创建SQL/测试文件、不执行PG或其它原生验证。其它后续业务缺项无需塞回此B1计划。
