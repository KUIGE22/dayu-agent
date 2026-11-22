# O20 F S0b 独立 code/data review R1

结论：CHANGES_REQUIRED；本次 open H/M/L **0/1/0**。唯一确定finding在实际验证controller的postspawn异常生命周期。完整候选store算法与现有47项实际验证未发现另一可定位缺陷，但尚不能接受本slice；不进入aggregate/commit或G1/G2/G3，不授权任何真实F服务。

## 审查范围与身份

Wb为O16-O20-Independent-F-S0b-worktree-20261122，基线8245e38747bf277d46fecb44dbaa03d85361b28f。批准plan-r2 SHA8e6479251c6fb3d94f9a4c760203d612e85359dd81054c6af2b515ee1e92f149；S0b GO7c014ce56676a6c13408b036bbe1e1c936f7bed1760e79cbc243a85fcad0e3dc；rootFD/ACL/retained-temp决定acb9ff46d266304af282068d785bb927f72524e8b73da14b7d1ac83bf35ae102。

实际审查全源store45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d、test d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19、controller2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740；相关S0a候选/完整read-facts类型；完整47tests及README仅本slice增量。输入freeze5ed2c50a2956a0d30621b2e3996f1df353d0e7501bd68c2a8370125f23b65474、implementation c40bc766c64ce59f65b9c10a7c699835126ef13e75019a20578f047b1b4dd51c、validation eabb35c7dd35307017768a36e927979f0cdc3c756ce3841d59dfac1fe2799d94均保留。

本审查只读原件及已知fixture root的lstat；不执行测试/Host/VM/peer/PG、不生成workspace前缀、不改已封源码和证据。报告路径为唯一新增写入。

## M-S0b-01-未修复-[中]-wait异常后未收割原子进程，仍封定可能由存活子进程写入的原始流

- **入口/文件**：workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py，execute，L362–400；具体Popen L372、记录实际PID L374、wait L375、except L377–378，随后无条件L380–397 chmod/fsync/close/fact两个raw。run最终将这些failures.raw写入terminal.available_raw，不能代替真实child终态。
- **反例场景**：Popen已成功、process.pid已知，但process.wait抛KeyboardInterrupt或其它异常而process.returncode仍None。KeyboardInterrupt是BaseException且Popen.wait允许在短暂等待后向调用者传播，子进程可以继续持有继承stdout/stderr FD；不需假设Popen未返回或PID猜测。此反例来自明确源码控制流，本轮未执行新故障注入，也不宣称实际四条工具发生过该异常。
- **实际分支**：catch只add('launch/wait', error)，没有保存/再使用原Popen对象作收割，没有检查returncode/终态，也没有UNKNOWN分支阻止封流；之后父进程对raw做0444/fsync并关闭自己的FD，两次读取可能刚好相等，于是追加FileRecord。fchmod0444不撤销子进程原已打开FD的写权，父FD关闭也不关闭子FD，因此此时仍可能后续追加raw或继续创建pytest fixtures。两次稳定读取只能证明读窗口一致，不能证明生产者停止。若同样的wait异常发生在fixture的ACL子命令，也由同一execute路径处理。
- **预期合同**：GO要求当前qualified R4证据生命周期、原实际Popen/PID/wait/raw-first、primary/secondary及独立closers。postspawn任何错误仍需跟踪原对象收割，只有终态已建立才封原始输出；终态不可建立则显式UNKNOWN并保留未封流现场，不能把时间窗的stable stat当作closed producer。不得自动重启命令或把首次异常被后续收割成功抹成PASS。
- **影响**：异常时可能遗留工具/pytest子进程；terminal可引用随后变化的“raw”身份，首错后单写者/不继续测试边界无法成立。本轮成功路径确实wait0并完成原始输出耐久，故不否认本轮47test/覆盖/strict事实；缺陷针对交付controller的必要失败路径。
- **建议窄修复**：保持production store/test字节不变。仅新代controller修复原Popen对象生命周期，显式区分未spawn/已spawn已知PID/已收割/终态unknown。wait或任何postspawn异常保存原对象和首次主错，仍尝试收割同一对象；即使收割成功仍失败，后续异常只作secondary。unknown不能fchmod/fsync/readback-seal正在写的raw或声称它closed durable；只关闭本方ownedFD并如实保留已知PID/unknown和未封现场。所有FD继续逐一close；不重启、猜kill成功或伪造waitrc。增加直接且有界的wait异常、收割后失败保首错、仍活/unknown不封流及双closer/secondary回归。controller-only修复不自动重跑原47/444/3491；只有受影响证据理由才重新指定生产测试。
- **严重程度/修复风险**：中/中，阻断当前gate；不涉及真实投资算法、G3部署或原三源协议。controller对finding最终分类和新fix GO负责；本报告只列未修复，不自行改代码/热修原final。

## 完整store算法审查结果

复核固定K四层只由原typed parent生成，job不另开槽；rootFD仅dup本操作所有权，不关闭caller原FD。逐层NOFOLLOW相对打开、owner/0700目录、named与held绑定；最终0400 regular/nlink1；nlink2按已接受补充决定保守INCOMPLETE。rootFD来自未来可信opener是已批准边界，不以组件未认证ACL泛列finding，G3认证仍缺。

完整origin/所有声明材料/F长度与裸hash/顺序由S0a严格codec核。每item新OEXCL temp→写尽0400/filefsync→独立双open→link不覆盖→parentfsync→仅本次成功temp unlink→第二parentfsync→final双open；items先于origin，origin先于proof。已存在完整同包才新put执行自身屏障并返回EQUAL；旧partial不补/不清/不换来源；同F异origin、异F和job授权冲突不覆盖。最后所有owned目录fsync、bindings及独立close均成功后才构造候选durable。

readonly没有mkdir/fsync/unlink/link/write/fchmod/reput/repair；先origin、后所有声明items、最后F。StableReadFacts逐次完整named/held/read-after/named-after stat9，CandidateFileReadFacts核两独立open一致，OpaqueObserved核manifest精确parent/F/完整declared refs/bytes/hash，最后目录/namespace复核；只返COMPLETE_BYTES_OBSERVED和historical_completion UNKNOWN。没有completion seal、历史ACK或来源认证提升。合法保留temp仅lstat、不读旧temp内容/不删除；foreign名/role/index/symlink/hardlink/缺项/多项拒绝。首异常与实际errno/phase/relative name保留，所有ownedFD关闭独立尝试；未发现可定位的生产store错误，不把有限测试通过扩成真实认证/介质或恶意同UID隔离证明。

## 实际数据核验

从final-inputs/validation/fixture-index/sourcecreation引用递归去重，共**283个原件引用**。每件两个同时独立NOFOLLOW FD读完整bytes，核两份相等、读前后full stat9/flags、named stat9、长度、SHA与pin精确一致；纳秒全过程Python整数，无JS Number中转。未为该结果扩大读取范围到无关workspace。protected before/after和S0a相关源pin一致，不重跑旧组件。

terminal SHA4ead28e2c5d70955ff7d24c47bfa13497d4cb1494963f876a199454f32de00f2：failed=false、errors=[]、source_before_after_equal=true。真实四条successful_history为strict PID55311/rc0、Ruff55318/0、pytest55320/0、coverage55377/0，raw先持久关闭再parse。strict实际filesAnalyzed4/error0/warning0；Ruff仅E9/F63/F7/F82。JUnit snapshot59487476254a4b71e5d882e749ee7acd13fcae03a55c434e3d819d163130f9d1共47test/零failure/error/skip；名字集合与47fixture setup case逐项精确相同。

fixture-index1135596a6355fe6acc07fe0e24204e616202a17b9bc51264bc0fd7ecec921e35：47根路径均属于授权workspace/prefix、唯一case和root，actual_pytest_PID均55320、COVERAGE_FILE精确本次final；setup原件base64与当前完整原bytes一致，receipt parent/root身份5、初始stat9、case/PID/coverage路径绑定一致；每条/bin/ls -lde实际argv/rc0、stdout一行及stderr空与无extended ACL setup断言相合。只核fixture root当前身份5，不伪称运行前后整个根full9不变。失败现场均保留。

coverage snapshot6e5473b2d6bcf7b57ae253dd6d348937e32e550c0a8fce5b7ae54bfaa55c135f只有完整生产store一件：line303/313=96.80511182108626%，branch91/112=81.25%，excluded0；combined92.70588235294117%不是line覆盖率，仍有10缺行/21缺branch，不声称全部失败路径均实测。

新authority writer controller.exclusive在任何body前核新OEXCL NOFOLLOW FD size0/flags0或64，若0调用一次native64再核size0/64；seal_bytes才write→0444/filefsync/close/parentfsync/独立读回，未出现C3自日志先写body的问题。sourcecreation记录的是已封源map与actual_method断言，不把最终stat64单独冒充原生调用之前的逐syscall观测；本轮没有查见逆序实际证据。工具自产coverage/XML被明确标为出生未资格，producer终态后独立snapshot再次经before-body64封定；原工具产物未被当作从出生已封权威。

## 残余、owner与停止

M-S0b-01交controller修复owner；production store/test无需为此修改。G1实际原同会话可信交付、G2原origin/完整历史closure/decoder、G3 Linux opener/UID/ACL/root/profile部署仍由原批准后续S1/S2与部署owner负责，本组件未实现也未准入。Mac synthetic47FS与候选durable不等于生产完整F、O20四写/Q32/资金闭环接受。原peer STOP、所有旧失败/metadata保留；无真实服务/网络/资金券商、无后续gate、未重跑测试。

本报告只读review后首次封定，open0/1/0，停止交controller。

报告创建事实：initial_flags=0，native_calls=1，before_first_body_flags64/size0；后续0444及文件/实际命名父同步。
