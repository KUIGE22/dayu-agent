# B1 前驱装配澄清 · 独立计划审查

本机系统时钟时间：2026-11-22T09:21:42.397622+08:00。目标 clarification.md，6442 B，SHA-256 `914ffba3c3fb03728067ca00c99f471f2d4335c688f2b47c7f95a50d18bdecfe`。只读冻结Git源、归档实物及已接受B1计划，未修改旧计划/独审、产品或测试。未执行SQL、产品、PG、VM、网络、provider或其它资格程序。

## 结论

**pass，开放 H/M/L = 0/0/0。可由总控作为本片前驱门的明确补充采纳；本审查不授予原生GO。** 此结论针对B1隔离登记/权限/原Q29事实读取，不是完整O16或90步共装的通过。

已接受R1计划第9行“原90及这两层成功提交”若按“在同一B1库执行全部90步后再执行原夹具”解读，确有与指定原fixture入口不兼容之处。本澄清应作为对该句的**显式解释修订**接受并与R1共同冻结，而不能一面仍声称完整90原生共装是本片已满足前置，一面只保存文件SHA。R1第64行的90源再核继续有效，实际目录覆盖必须另列。

本片变为按已指定原O20发行组件的真实装配验B1，是有直接依赖事实支撑的范围划分：B1仅登记身份/授权并读取原Q29、ARC和预算父件；不执行完整O16/cohort业务、费用或A2消费。指定原fixture能实际创建该读取链及原角色/guard，后续真实发行和目录冷读仍是硬前置。没有发现必须先走完整D.2而不能单验该组件的现行源要求。完整原90/O16/cohort的安装、运行与同批证据保持未完成门，不能用本片替代。

## 独立核对

### 固定源与真实事务顺序

从 `505c4338d25640d2d37efc399d8a510443992cd3` 的Git对象逐件复算澄清L18–37的20个源引用，均匹配其完整SHA。另实际读取并复算bootstrap `9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6`、original395 `2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e`，以及原 `_V6_PINS` 的七份归档文件，摘要一致。bootstrap和original395原件确实各有自己的BEGIN/COMMIT；它们的历史诊断/执行限制不被本澄清取消，任何新原生执行仍须总控另行固定scope/输入后GO。

|步骤|直接来源与核对结果|
|---|---|
|新独占cluster/库、bootstrap与original395|`test_b0_shadow_execution_v6_boundary.py:124–166` 的 `_shadow_v6_database`。L139–145通过AUTOCOMMIT连接分别执行两份自带事务的原SQL；不是把它们再包进一个外层admin.begin。|
|七份v6与job-owner-access|同源L146–150在一个admin.begin里执行有序 `_V6_PINS`，再执行固定candidate。L151–158以真实临时LOGIN配原app成员/SET ROLE方式，属于原发行夹具，不替代B1两新LOGIN的直接认证正例。|
|确认→dispatch→claim|原O20源L152–169的 `_install_predecessors` 顺序一致。确认源L44–48把Q77 codec和O15确认放同一事务；dispatch、claim各有各自admin.begin。|
|research routines/权限、owner coinstall、sent-cost fixture|上述同一 `_install_predecessors` 最后admin.begin包住三项。`o28_research_parent.py:52–61`包含原CREATE/ACL/policy、父表锁策略及O01候选；`install_sent_cost_fixture`调用其既有原知识/guard/ACL/候选组合。澄清没有重写这些原组合。|
|真实BOUND父件，再安装no-send/issuer|原O20测试L622–624确实先 `_install_predecessors`、再 `_seed_case`、再 `_install_issuer`。后者L172–186在同一事务先装原no-send/guards/writers，再装issuer。澄清没有凭空改成方便安装的另一顺序。|
|B1新DDL之前|必须由原真实受限app完成ISSUED，并以独立新连接冷核实际Q29/ARC/Q30及原目录身份；这仍是待执行门，静态安装函数或SQL文件存在不能替代。|

### 90项保护不等于90项安装

固定 manifest `install-assets-a2-v2.json` SHA `90d7b372cea697ae43afd8b7e10c7686a65c04f7d18dc21eb4c7b24defc02673` 实有90步：前三verify为original395保护、O15确认、已有config binder；后87步是apply。各verify不是“再执行一次那份SQL”。

原确认资产含裸 `CREATE FUNCTION dayu_platform._stage_o15_assert_system_v1` 等定义。若先照夹具安装它，再把verify源当apply执行，必有重复对象风险；反过来假设完整D.2自动替代原 `_install_predecessors`，又会遗漏它所显式组合的研究/费用原例程及上下文。`utils.install_shadow_o16_mixed_runtime` 的manifest处理本就分别实施verify/apply；不能将文件列表等同一串可盲执行SQL。

完整 `install_shadow_o16_runtime` 要求已有实际Q0/cohort/本库身份，mixed入口还依D.1及自己的本库目录。它们是更大的、另有前驱的装配门，不是本B1测试可随便借用的空库补全器。澄清L12–14准确将90个源的执行前后字节保护、当前能独立核到的目录项、以及完整O16原生共装分开。未逐项测的目录必须标未测，本报告不把20源或90源的SHA提升为运行验收。

## 五个审查视角

- **Architecture boundary**：B1仅在隔离组件库建立实际角色/登记/恢复scope，保持R1的reader返回边界。完整O16部署、HostA2、PG外独立证据及四写消费仍由后续owner；不从本库自发构造准入。
- **Best practice**：使用原有真实fixture和事务边界，执行前后护源，DDL前独立冷读实际函数/ACL/guard/OID，避免重复裸CREATE与IF NOT EXISTS收养。组件测试的真实PG证据仍必须采集，不降成静态测试。
- **Optimal solution**：在已指定O20组件链验B1，比为无关O16/cohort配置强行运行完整安装器更忠于当前读体依赖。若本链的实际关键目录或权限不符合R1，应该停止，不补造或扩权。
- **Overengineering**：未引入新installer框架、迁移编号或通用条件安装器。三verify/87apply仍由原完整安装器负责；本片不复制其逻辑。
- **Overcoupling**：组件的真实B1权限矩阵与完整O16同批业务各有验收门；既不强迫全部业务先跑完才单验登记读取，也不因为组件成功就关闭业务门。

## 必须保留的运行门与报告口径

1. 总控采纳时，将R1计划和此澄清同时钉为实际B1安装说明；旧accepted文书保留，不在记录中假称原“全90实际提交”的强解读已经满足。新两文件允许集及R1全部表、ACL、角色/锁/13条异常映射保持。
2. B1原生GO前固定所有实际递归依赖字节及新SQL/测试身份，使用新专属cluster。每个安装事务实际成功提交，随后真实app发行和独立Q29/ARC/Q30读回齐全才到B1DDL。前驱缺失、同名冲突、实际有效权限漂移或guard不符即留证停止；不采用重复安装/收养/关guard/扩大权限。
3. B1DDL前后的实际身份、函数签名/owner/config/body/有效ACL、父行锁权限、Q29/Q30 ENABLE ALWAYS及原guard、历史proposed trigger缺席必须落盘。90源逐字保护单列；局部verify目录只覆盖实际对象/字段，不泛称90项原生通过。
4. 本片真实LOGIN、租户/job拒绝、管理撤销竞态、RC锁和异常、RR旧快照/新backend与零业务写矩阵全部保留，不因更换对“90”的解释而减测。原O44→Q15和原经济守卫不动。
5. 后续完整O16/cohort的90步实际安装和业务验收必须独立完成。本B1组件数据库不能未经完整前驱核验/相应门就晋升为同批运行库；B1没有consumer、provider、Q32或HostA2资格。

没有新增开放finding。上述是采纳澄清及未来运行必须遵守的边界，不是当前已有的原生证据。是否发B1原生GO仍由总控决定，本审查在此停止。
