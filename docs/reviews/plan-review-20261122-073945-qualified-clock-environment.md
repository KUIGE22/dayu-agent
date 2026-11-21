# Outcome 最低版本时钟环境修订独立计划审查

**fail / NOT_READY。开放高／中／低 2／1／0。** 该结论限于运行环境修订。原读体计划的接受状态属于其既有记录。

审查对象为 docs/reviews/plan-amendment-20261122-outcome-reads-qualified-clock-environment.md，13117 B，SHA-256 0b64a2ed214a589de20eba5338b583e111403afbe9e20c9bd406cba007e5a27c；准备清单回执摘要 38365495cd3cd79d602400ac822933d539d539a061dd291ce33444748de8fdbb。源基线 6e96f0a8132eae0173f54965b2dcc10c0d684f2f，tree c5de63e55a7e7e42b2c9cdfd91265a968b0e3255；原计划 5ae5acf7…、时钟源 9b4cf9af… 均复核相符。本文只读源码、文档和已有本地 QA 记录。没有调用 VM、容器、时钟、数据库、测试或网络。

## 已核假设

- 原镜像的一次 _sample_linux_host_store_clock_v1 调用公开返回 CLOCK_UNPROVEN。process_liveness.py:1540–1567 在实际时钟取样前核验 kernel、架构、ABI、glibc。三组既有环境元数据分别为最低镜像 2.36、另一镜像 2.41、现存 VM 2.39。与原 guard 对照可证两个镜像均有不满足项；首次失败的最先底层原因及 VM 原时钟能否成功仍未知。
- 本次范围合适。采用固定 CPython、723 项常规 stdlib、一份明确归属的常规别名和三个确定 SONAME 的任务私有库，保留发行 ELF 的 PT_INTERP，以原 VM loader/libc 验证映射；独立检查 SQLite 扩展与实际 libsqlite3 及 3.40.1 查询结果。27 个本地 wheel、pip 本地来源、D10 #3/#5、第三项有限源码及双安装根均可分别计量。应保留 VM UID501 与原容器 UID1000、管理通道与容器 network-none 的事实区别。任何额外 wheel DSO 系统依赖须按准备门的只读实物清单冻结。
- 编码、SQLite 物理边界、原完整 boot 历史、真实时钟以及安装来源各有独立证据需求。原 3652 的负例、Darwin 的阴性、裸 VM 的系统版本、交付计划及候选源码不能单独支撑最低版已安装 DISCOVER 正向。本次不涉及普通准入、peer 资格或新的平台试验。

## 开放发现

### E1 未修复，高，数据库父链及任务根之外的写入

**位置与类型**　修订案 L26、29、39、43，工作目录、可恢复性及文件所有权。**当前写法**要求在 /var/tmp 中创建唯一任务根，将两个安装、fixture、日志放入，并声称所有写入限于该根。**直接证据与反例**　host_store_v3_quiescence.py:121、713–735、1000–1012 对从根开始的每一级父目录检查 group/other 写位，对 sticky 目录没有例外。即使创建的叶为 0700，祖先若为 1777，真实读也会在进入 SQLite 前失败。旧 QA 的 old-product-v2-pytest.log 已记录同一 PATH_COMPONENT_MODE_INVALID。另一条路径会产生看似正向却越界的结果：外部 installed_cases.py 使用 first.native_workspace；tests/application/test_host_store_v3_first_admin_preimage.py:59 的别名落到 test_host_store_v3_schema_fence.py:81 起，该 fixture 显式把 TemporaryDirectory 建在 Path.home().resolve() 直接子级，忽略 TMPDIR。pip 本身也可能在其 --target 以外创建临时目录。**影响**　可能无法执行受检数据入口，或在任务范围外生成/删除 fixture，违反逐项回收承诺。**修订与验证**　以 VM 实测、归属 UID501 的真实 home 下新建一个独占 0700 任务根，先读取并核对从 / 到其父链的类型、链接、uid/gid、模式及挂载，禁止改 HOME 或 chmod 既有目录。固定 QA 对真实 database workspace、安装根、pytest basetemp、pip 临时/cache、OUT 的明示传入方式，尤其不能沿用直接在 home 造 sibling 的 fixture。把 TMPDIR 设置为本次根下的实际目录并读回 tempfile 选择，记录 pre/post 路径与清理归属。环境元数据尚未给出该 VM home 实际模式，有效父链必须在准备门实测；不能凭用户名猜路径。**修复风险**低。

### E2 未修复，高，既有 fixture 的合成时钟可一直存活到“真实”读页

**位置与类型**　L39–41，测试和生产调用边界。**直接证据与反例**　installed_cases.py 选择 first.native_first_admin。test_host_store_v3_first_admin_preimage.py:885–896、933 在 fixture yield 前替换 HostStoreClockV1.sample，替代函数组合真实 wall/monotonic 数值与合成 boot。替换持续至该 pytest fixture 收尾。现有 installed_cases.py:218 起的 readonly_guard、:263 起的 observe 只增加 SQLite 读写审计，未恢复 clock。:329 起按页面本身的 UTC 计算 lease 期望，因此数值合法或 lease 分类一致都不能识别这个替代。**影响**　可能在未调用安装包原时钟的情况下取得页面，并误计为最低平台资格；原函数源码哈希和解释器元数据不能证明当次 dispatch 到该原函数。**修订与验证**　固定准备 fixture 的 writer 与正式取页的 reader 各自作用域。可在无 pytest clock patch 的独立安装读进程中重开已冻结的本地 fixture，或提供同等明确且可核验的恢复与函数身份依据。规定首例的未替换 class method/实际安装模块来源、健康回读、真实采样关联及失败时零正向输出；不得为举证包装或注入 clock。冻结能履行此约定的 QA driver，另行标注 synthetic writer 阶段。**修复风险**中。

### E3 未修复，中，第一次原时钟结果与后续候选数据之间缺控制点

**位置与类型**　L24、29、31、39–43，放行顺序。**当前写法**准备证据后只设一次 native GO；L41 称一次非空 DISCOVER 成功后继续其余数据和第二根。**直接证据与反例**　既有 installed_cases.py:620 起一次 pytest.main 调用多个数据用例。成功后继续读第二页/跑后续用例前，不能依据首例结果交回并等待独立的候选数据 GO；若失败，普通多用例调度也可能继续后续用例。**影响**　第一笔失败难以保证停于原边界，首例正向未复核就可能被扩大为双根或全量通过。**修订与验证**　列三个可停下的阶段与各自输入、最小输出和继续条件：只准备及读取环境证明，单次未经替换的原时钟门，随后才执行冻结候选在两根的数据验收。若选根1一条真实非空页承担首钟门，应让该一次独立调用返回后退出，交回其安装、W19、页和健康退出收据，再由总控决定后续批次；若选独立时钟入口，就分别记录源时钟与安装数据证据。计划须固定一种方式，失败原样留存，禁止改环境轮试。**修复风险**低。

## 后续责任

计划作者处理 E1–E3 并提交新 SHA。准备阶段未取证的 VM home 父链、真实依赖闭包、原时钟成功、两个安装根的数据结果分别留给对应门槛。两项已停止的 peer 资格工作保持停止。本审查未改生产文件、测试、原接受计划或现有 QA 工件。
