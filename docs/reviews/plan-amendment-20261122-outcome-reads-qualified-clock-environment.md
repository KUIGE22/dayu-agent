# Outcome 恢复读最低版本环境修订提案

**PROPOSED_FOR_INDEPENDENT_REVIEW · 环境前提**。仅修订原计划第94、96行中，承担“最低版本下真 DISCOVER 与两个实际安装根”验证的运行环境。原计划 SHA-256 为 5ae5acf7da51709a7677cc5f39eef939b37d794b1886a2813a48fbc05b79e91d，所在工作树 O16-Host-Outcome-Recovery-Reads-worktree-20261122，分支 codex/o16-host-outcome-recovery-reads-20261122，基线 6e96f0a8132eae0173f54965b2dcc10c0d684f2f，tree c5de63e55a7e7e42b2c9cdfd91265a968b0e3255。实现专员同时在该工作树工作，当前变动中的三项生产文件及测试没有被用作本提案的最终候选。待代码与两个 wheel 封盘后再记录候选 SHA。下述准备、真时钟测试、安装结果分别有独立证据和门槛。此文没有给予执行 GO。

## 观察与现有证据

原最低镜像 sha256:3652aae2d353a6ab1eec12747f63977222821ddef227b0b4b75aeb655784e8fb 中，原时钟入口已有一次真实失败，退出1、HOST_STORE_WRITER_CLOCK_UNPROVEN。QA 根目录 host-outcome-recovery-reads-native.lbdz1f9t 的 linux-clock-source-first-observation.json SHA-256 536d547709f34753c505d69c9f9d095fc21cd8d3df1b7f90061362cf341b4f82，保存命令、stdout/stderr 和读取的源码身份。controller-clock-profile-prerequisite-diagnosis.json SHA-256 550a759dc515a4c2ffe1fbc769e10dedadf28a5f75e4a2a6d8c393ff93b074a5。dayu/process_liveness.py SHA-256 9b4cf9af055599d9394b1242f4138b2592fe3cf253e44a4e8e3763142ecd75f5 的 _linux_profile 在采时之前核 kernel、机器、字序/宽度及 glibc 身份。原镜像 glibc 2.36，另一个已有镜像 2.41；两者均不满足原 2.39 等式。只能确认这一独立不满足项，原错误没有公开最先抛错的底层分支。本次未再调用时钟。现存 Colima default VM 的 kernel 为 6.8.0-117-generic、aarch64、glibc 2.39、UID501，但自带 Python3.12.3/SQLite3.45.1。因此这台 VM 只提供了要核实的系统基底，尚无最低版本成功证据。

## 仅供准备使用的文件来源

以下 SHA 均指文件实际字节。外部准备资料固定在 QA 根的 qa/qualified-clock-environment-plan/。本次只盘点了发行文件和 VM 系统库，没有在 VM 建目录、安装解释器、加载候选或采时。

|范围|来源 → 新临时任务前缀|核对方式|
|---|---|---|
|CPython|3652 /usr/bin/python3.11 → prefix/bin/python3.11|2ceb9199570aaf34a254b9ea88b1d77f38530833e2a12688d002a59c905b51b2；保持可执行权限，使用该实际文件入口。|
|stdlib/可加载扩展|3652 /usr/lib/python3.11/<relative> → prefix/lib/python3.11/<relative>|python311-stdlib-regular.sha256 实测723个常规文件，清单摘要 c06c5acf5d4b51163f92584ca07629da985dfff9363ee271d020b96eafaf9969。按相对 POSIX 路径排序，每行小写 SHA、两个空格、原路径、LF；不收 __pycache__、pyc/pyo 或 symlink。_sqlite3.cpython-311-aarch64-linux-gnu.so 已在清单，30a919a4b9aa027e87f81788cb895a6e8d09a597b9d3308aa37904a509b71ed2。|
|唯一 stdlib 别名|把上述已核 _sysconfigdata__aarch64-linux-gnu.py 的原 bytes 复制为同目录 _sysconfigdata__linux_aarch64-linux-gnu.py|均 77bb684e788029c4ba97809de922af31eeffb0d0a8859ff843b37a21d75b3123。另一个原 symlink sitecustomize.py 指向镜像 /etc，不收该链接/目标。使用 -I -S -B，不执行 sitecustomize。|
|三个私有非 glibc DSO|3652 /usr/lib/aarch64-linux-gnu/ 的 libsqlite3.so.0.8.6、libnsl.so.2.0.1、libtirpc.so.3.0.0 → prefix/lib/task-dso/ 下的常规文件 libsqlite3.so.0、libnsl.so.2、libtirpc.so.3|前者 1da497e08d6343387879262c2be006e4801cb32d94f2868966747c1c5a6d1ede；后两者 fd644fad65d2142e5a4c532ca7c9e1ed874d97cf9f1e65dc089d42d440e6238b、33cb81d22a00ece4f9d82f7c399237a6fd36269f2f9181041b3dc7b83e74bafb。镜像解释器+全 lib-dynload 的 ldd 清单含26个 DSO 名；两项在本 VM 常规路径/原 ldconfig cache 中缺失。SQLite 原 VM 有同 SONAME 的较新库，所以必须验证实际加载的是原3.40.1。|
|测试/运行依赖|3652 /qa-wheels 的27个已缓存 wheel → 独立 wheelhouse/；仅原 pip-23.0.1-py3-none-any.whl 用作本地 wheel 安装器|27项原清单 old-binary-wheel-sha256.txt 在此前首发 QA 的 qa/ 下，SHA 059d10ac43cf1a251d1dc47ae340d2fe299f886ac5f0dc0acb3259f475951cd8。本次按 basename 核了宿主缓存27项；镜像 /qa-wheels 相同表复算一致。pip 文件取自同镜像 /usr/share/python-wheels，SHA da59ca7250b6284ac0e77a9d287004ea090bb0e30e0c9451c0e34398d45596ba。固定文件清单而非解析和下载最新依赖。|
|VM 所有的 loader/libc 与系统库|现有 default VM 原发行文件，全部只读引用|/lib/ld-linux-aarch64.so.1 实物 SHA 393384096ffa869e1be20d2f91fdf08dfadb9f3e531dfe724085d8501d3f85d9；VM libc.so.6 为 fe5966a43e068ad7cb389c3affa069f4ee6f296e07d7ccc0398a23cfde4f0b7e。vm-system-dso.tsv 24行（23个系统依赖及 loader），规定 SONAME、已解析绝对路径、SHA；清单 SHA f8597d7a9aa30c7fe12b3f9fb81fd77cae69b489fdd9cdd7bbb07161d3f2b1d9。额外系统库只许从实际 VM root-owned 发行路径读取，并在准备门将可重复的 wheel/import 闭包逐文件记入清单。|

正式输入另含总控冻结的候选三生产文件、实际测试/fixture/只读 payload 和分开生成的两个候选 wheel 及其 build/source/RECORD/D10 证据。准备时不得将 checkout、旧 wheel、容器 site-packages、用户 home 或整个 /usr 和 /lib 树混入验证环境。实际 candidate 输入出现前允许完成裸 Python/SQLite 准备；不能推断候选可运行。

## 第一门 · 总控准备 GO 后建立最低版本环境

1. 在现存 default VM 按 UID501/GID1000、umask 077 做准备。总控元数据观察 bea650 记载 / 和 /home 均为 root:root 0755，设备 64769，inode 分别 2、1135。实际账户 home /home/wsk.guest 为 501:1000、0750、同设备、inode 262145。准备开始时逐级 lstat，读取真实挂载、目录类型、所有者、写位及设备/inode，并对照 pwd 中该账户的 home、Path.home() 和可用空间。原目录不可为链接，不得有 group/other 写位。任一不符即退回，既有目录和 HOME 均不改动。用 mkdtemp(dir="/home/wsk.guest", prefix=".dayu-outcome-read-") 独占创建一个 0700 任务根 R，核对属主、设备/inode 并保存路径和创建收据。创建 R/prefix、wheelhouse、deps、install/{1,2}、harness、fixture-inputs、freeze、out/{prep,1,2} 及各自 tmp、cache、日志，始终在 R 内。向已建空目标输送已知离线镜像/缓存的清单项，拒绝绝对成员名、..、重名、链接和特殊文件，逐文件核尺寸、SHA 和最小所需模式。VM 与宿主的既有本地管理通路只传文件/命令，容器 network=none 仍单列。系统配置、全局安装及服务保持原状态。

   每一进程以本阶段 OUT 为 cwd，设 TMPDIR=OUT/tmp、TMP/TEMP 同值，XDG_CACHE_HOME=OUT/cache、PIP_CACHE_DIR=OUT/cache/pip、PIP_CONFIG_FILE=/dev/null，实际 pip 加 --no-cache-dir、--isolated、--no-index，pytest writer 加 --basetemp=OUT/pytest-tmp、-p no:cacheprovider 且禁第三方插件自动加载。限定 manifest、wheel target、fixture、stdout/stderr、oracle 与导出路径均在 R；-B 禁止写安装区的字节码。每阶段先后读回 cwd、实际环境、tempfile.gettempdir() 等于 OUT/tmp、前缀/父链实物和任务子树清单，发现越界、换代、未登记写入即保留事实并停。QA writer 显式在 OUT/tmp 下独占创建各 case 的 0700 workspace。仅在该根按原 build_host_store_default_path(workspace).parent.mkdir(parents=True, mode=0o700) 建数据库槽，交既有维护 resolver 与 generation owner 核验。禁用 first.native_workspace 和任何调用 schema_fence.workspace 的别名，它们直接在 Path.home() 造同级临时目录。QA fixture 将其自己的 workspace 明确传给 writer 数据构造，不能通过修改生产 guard、全局 tempfile 或 home 达成。
2. prefix/bin/python3.11 从刚复制的常规可执行文件直接启动，保持 PT_INTERP 原样指向 VM 系统 loader；用原 prefix/lib/python3.11/os.py 作为 CPython 的前缀地标。不得把“argv 路径看起来正确”当成已成功重定位。若采用发行 ELF metadata reader，只读其 ELFCLASS64/AArch64、PT_INTERP、DT_NEEDED/SONAME/RPATH/RUNPATH；系统上没有 readelf 时，已知可信发行二进制可用 VM /usr/bin/ldd 与 ELF64 头 program-header 的只读解析交叉确认，均不运行 Dayu。不更改 ELF、loader 或 libc。启动仅该测试子进程使用 LD_LIBRARY_PATH=<绝对prefix>/lib/task-dso，目录恰含上表三项且无 symlink。清除继承的动态链接注入选项/用户库搜索路径；不设置 PYTHONHOME/PYTHONPATH，不重写 HOME，不带全局 .pth/site 初始化。Python 用 -I -S -B。把 prefix 根以外的系统 Python3.12 路径、用户 site、原镜像 dist-packages 或 checkout 出现在实际模块源中视为准备失败。若 CPython 在 stock launcher 下未按相对地标找到非冻结 stdlib，保持配置记录、停止，不临时改解释器路径或借全局模块填洞。
3. 先在全新短命进程内记录 sys.executable 真路径与 SHA、sys.version_info[:3]、sys.prefix/exec_prefix/base_prefix、sys.path 来源、sysconfig 的 stdlib/platstdlib、encodings 和 sqlite3 包、_sqlite3 扩展、ctypes/crucial deps 实际 origins。冻结及 builtin 模块按 interpreter/frozen 类别记载，stdlib 实物来源由非冻结模块复核。必须实见 3.11.2、SQLite 3.40.1（sqlite3.sqlite_version 和内存库 SELECT sqlite_version() 两路）、little/64位/aarch64、kernel 6.8.0-117-generic、os.confstr("CS_GNU_LIBC_VERSION")=="glibc 2.39" 和真实非 root UID501。记录开库/UTF8/UTF16 及普通标准库可运行性。仅对 trusted stock prefix 可执行/extensions 用 VM ldd（不得显示 not found 或无意绑定）；用该进程本身已加载文件清单只读核对真实 loader、libc、libsqlite3 和 _sqlite3 的路径/设备/inode/实物 SHA 与规定值，并验证实际系统 libm 等仍来自 VM。系统 SQLite 系统包名/SONAME 相同也不能替代已钉住的实物。wheel 自带 DSO 另按各自 RECORD 和允许路径核验，不把它们加入全进程的三文件 LD_LIBRARY_PATH。旧 umask/环境、系统缓存与源均不写。本步只证明运行时依赖和最低 ABI，不能证明原 Dayu 时钟来源。
4. 在此解释器以已核 pip wheel 为本地导入源，显式传27个 wheel 路径，固定 --no-index --no-deps --only-binary=:all: --no-compile --disable-pip-version-check、上面的缓存设置及 --target=R/deps。核实每个原 wheel、落盘 package/ELF、RECORD 和安装器重写的脚本。-I -S -B 仅显式加载 R/deps 中所需中立包并核实际 origins 和 native 映射。此门无 Dayu import、fixture writer 或 clock。缺离线依赖或 ABI 不合即留具体 filename/SONAME/符号及读到的映射。准备程序只输出 prep-receipt.json，包含 R、祖先、源/目的清单、prefix/系统库实际映射、最低版本、临时目录与目录前后清单，退出并停止。成功准备收据须由总控独立判断并另下首例 GO。

## 最低环境验证范围

|运行处|可取得的证据|仍须核实的条件|
|---|---|---|
|原 3652 容器|保持最低 3.11.2/3.40.1 离线 data-only SQL、编码、错误/退出回归；保留一次既有原 clock 失败|不重复该失败探针，不把该 lane 的 SQL 成绩换算成 DISCOVER 正向。|
|原 Darwin 两 profile|按原计划完成 EXACT、理论分类、原 source-unavailable 的真实返回|单列各自覆盖和阴性结果。|
|通过准备门的 VM prefix|相同最低 Python/SQLite 和实际 VM 原 glibc，在两套真实安装根独立核验 EXACT 与 DISCOVER|须每根均取得全套实物 readbacks。裸 VM 自带 Python 或仅满足 kernel/arch/libc 元数据的结果不能计入。|

## 独立 QA 入口和冻结边界

独立 QA 作者按本修订在外部 qa/installed-read-preparation-r1/ 新建 prepare_prefix、fixture_writer.py、read_one.py、verify_case.py 及 case-manifest.json。各入口和它们直接使用的中立 oracle 原件均以逐文件 SHA、长度和仅有的导入/参数清单封盘。旧 preparation-receipt、installed_cases.py 及其 pytest.main 出口留作原记录。可复用已冻结的标准库独立物理 oracle/CBOR 算法；reader 的可执行部分是单一具名 QA 入口，生产入口直接使用对应安装包，当次不动态载入 fixture/oracle 代码。验证器在另一进程核原始 bytes。启动器不含自动衔接三个 GO 的路径。

两个 clean build 固定生产三文件、完整 wheel/RECORD、D10 十叶中实际 #3/#5 变化、第三文件 agent_execution.py 的有限依赖以及冻结的 case/oracle 输入。构建输出全 bytes 相等仍分开记录。每个 wheel 只装入自己的全新 R/install/N，逐项核对来源与实际文件。候选 freeze 仅绑定本次测量的输入；该候选的实现验收、数据接受及独审在原计划证据齐备后处理。准备门可先验裸运行时，首例 GO 前须具备完整候选/QA 清单以及两个已知 wheel 身份。

fixture_writer.py 接收 R、root 序号、case ID、专属 OUT、输入 manifest。case ID 只能选择已冻结 fixture，不允许传 Python 名/表达式。它以单独 writer 进程装入该根及测试依赖，使用上述显式 workspace 构造合成结构或实际 NO_IO/SEND 的本地事务，标签固定为 SYNTHETIC_WRITER_CLOCK。凡 fixture 需要替代 writer clock，其影响只限 writer 进程。首例只造一条有唯一原 NO_IO、可追溯且已提交的 escrow，页大小1，无后续页。使用固定的历史 synthetic boot/时间和合法完整 A0/W19，真实 reader 自己按原全链规则处理连续性。单独标记其它结构性 fixture 的来源。提交完毕生成 manifest 中固定的 canonical request.cbor、物理/逻辑快照、W19、与时间无关的期望成员和 oracle 输入。keeper 在此已提交的 workspace 保持本任务已有 SQLite 连接以保留 WAL/SHM，冻结后不再执行写事务。交接只给规范绝对 workspace、这些有 SHA 的常规数据文件及 READY/停止文件；不传 Python 对象、打开的描述符或可调用参数。keeper 的退出和 sidecar 收尾在读后取证之后单独记录。

read_one.py 接收本次 R、序号、冻结的 case ID、workspace、request.cbor、freeze manifest、独占输出目录。启动进入新 exec 的 prefix/bin/python3.11 -I -S -B，先核路径、脚本/请求/input SHA、本进程 flag 和 TMPDIR。sys.path 只额外放对应 R/install/N 和 R/deps；不放测试树、另一个根、checkout 或用户 site。reader 只能直接导入已冻结标准库、安装 Dayu 和所需固定依赖。禁止 pytest、fixtures、mock、writer 脚本、任意按入参导入模块、替换/包装类方法或注入 clock。每进程恰处理指定的一次请求。记录 interpreter、SQLite、glibc、实际映射、所有已导入模块 origin 及对应 installed/RECORD SHA；builtin/frozen 分列。以安装包定义的 HostStoreClockV1.__dict__["sample"] 和其全局所指 dayu.process_liveness._sample_linux_host_store_clock_v1 为目标，核对类型是原 Python 函数、module/qualname、各自 globals 是实际安装模块字典、对应类属性与模块函数对象同一、code 文件/首行与从已核源独立 compile 后同名 code 一致。前后均保持同一引用。冻结读体有且仅有经过上述方法的一次采样，发布字段取它的 utc_us；读体/字典/源和实页共同核验，不能用合理 UTC 或 lease 分类单独推定 dispatch。reader 不另行调用时钟。

对实际读连接保留 SQLite 原生 authorizer。reader 以 sys.addaudithook 仅记 sqlite3.connect 的 URI，要求当次读唯一连接至规范库 ?mode=ro。在 dispatch 前临时设置当前线程 Python profile 的单一函数入口条件，即已核原 _begin_receipt_history_v1 的 call。此时原持有者已经连接并完成登记、尚未执行 PRAGMA query_only=ON/BEGIN。从这一帧的 held._connection 给实际 sqlite3.Connection 安装 set_authorizer（记录 SQLITE_READ 及表列，拒绝 INSERT/UPDATE/DELETE）及 set_trace_callback（记录 PRAGMA query_only=ON、BEGIN 和冻结 case 指定的 lookahead 查询）。随即解除 profile，原读执行前核已解除；回调不读取时钟帧，不采集栈，不变更函数或模块绑定。保留仅用于关闭检查的同一连接引用，核挂载一次、连接模式、事务语句、业务读轨迹、无 DML 与最终已关闭；不在回调中重入查询。原物理清理的错误优先，失败保留原错误与已取得的审计，不输出成功页。独立 verifier 的快照连接与 reader 连接分进程记录。

## 第二门 · 根1一次非空 DISCOVER

总控仅在接受 prep-receipt、复核 freeze SHA 后下独立首例 GO。安装输入核对并由 writer 完成根1首例，keeper READY 后携带已冻结的输入单独 exec read_one.py，唯一入口为安装 contracts 的 request decode/encode 校验、原 _observe_host_store_outcome_recovery_candidates_v1、原 response encode/decode。请求为 canonical {0:1,1:1,2:null}。原方法持有历史、采时、核 W19 并按原顺序退出。保留 raw-page.cbor 或原始异常而非部分 response。独立 verify_case.py 核 W19 epoch/head、恰一预期成员及 null continuation、页面真实 UTC 在原合法范围、lease 按已知成员和返回 UTC 分类，独立编码整个预期页逐字节比较，核 W19/P15/业务行/归档前后快照、原 generation 可重新 EX/recheck、无 active/poison，原读连接再用时报告 closed。reader 写入本身的 close/owner 状态和原错误，验证器只能读取这些记录和自己的独立观察。存输入 freeze、源/模块身份、命令/退出码、stdout/stderr、W19、原页/异常、SQLite 审计和健康证据于单独 first-clock-receipt.json 引用的常规文件。首例 reader 调用一次即退出；keeper 在该次读后快照完成后收尾。协调入口无论成功或失败都在此停止。交回首例原始证据前后均不自动执行第二页、其他 case 或根2。若失败则保存原 CLOCK_UNPROVEN 或更早实际错误与阶段；底层原因未公开时登记未证，不重试、不迁换环境、不造正向。

## 第三门 · 总控接受首例后单独下达后续数据 GO

只有总控独立接受 first-clock-receipt 并核对同一环境、两 wheel 和候选 freeze 后的 NEXT GO 方可运行剩余冻结用例。按原计划分别在根1及根2以各自 fixture、各自 fresh exec 采集 EXACT 活/封归档、DISCOVER 空页/非空有序页/续页、lease 活/到期及规定的故障和关闭优先级；根2必须自行取得真非空页。每次请求按 case 单列真实来源、原始输出或失败、SQLite 只读证据、环境身份及前后快照。根1已接受的首例可逐字引用其收据；不能替根2记成绩。3652 离线 SQL/data-only 和 Darwin 的真实阴性分别登记。任一缺证照实登记，停止相应执行并交回总控。

此前两项已停止的 peer 资格工作均保持停止。这里验证同进程原时钟与 SQLite 私有读，现有 compiled/missing 11/33、ordinary admission、PG 四写、首个 C1 及完整业务目标均按原状态。总控处理各门证据并确认保全外部数据后，仅清理初创收据列名的 R 及自身临时容器；重查绝对路径、UID/GID、挂载、dev/inode 与清单，路径换代、外来文件或归属不符则保留并报告。保留原负例、原准备材料、双构建证据和各新收据。
