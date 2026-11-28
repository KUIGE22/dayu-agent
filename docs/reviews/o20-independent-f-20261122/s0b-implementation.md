# O20 F S0b 有限候选文件组件实施

实际时间：2026-11-22T13:39:40.233379+00:00。授权基线8245e38747bf277d46fecb44dbaa03d85361b28f。完成本限定候选组件/真实自有FS验证，**待独立code/data审查，非正式F来源、部署或完整目标接受**。GO7c014ce56676a6c13408b036bbe1e1c936f7bed1760e79cbc243a85fcad0e3dc及补充acb9ff46d266304af282068d785bb927f72524e8b73da14b7d1ac83bf35ae102保持。没有commit/PR/下一slice。

## 范围和最小接口

仅新增dayu/services/internal/o20_f_record_store.py、tests/services/test_o20_f_record_store.py；tests/README只加一条本组件命令/边界。实际完整typed控制器在workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py，按已审R4源码复制，只调路径/测试/解析根绑定，保留当前失败命令不可变argv/PIDrc/phase、成功history、原主错/独立closers的生命周期。static实际四输入=新store/test/controller+当前S0a codec，无新增helper诊断豁免。

入口只strip计划leadingunderscore为store_candidate_once_v1(root_fd,parent,f_bytes,origin)和read_candidate_v1(root_fd,parent)，无兼容wrapper/reexport/包导出、CLI/root opener/socket/B1或来源认证。固定K tenant/invocation/version/intent，job仅parent授权资料，不另开槽。OriginBundleCandidateV1含canonical原manifest和固定role/index原bytes tuple；复用S0a核完整12项声明与原parent/F身份/长度/hash、cap和顺序，shape自洽不自认证G2。

## 实际FS算法

trusted owner-rootFD由调用方持有，组件dup自用且只关闭自己owned FDs。四层固定canonical K和items目录，heldFD相对NOFOLLOW，逐层owner/0700/命名绑定，final regular0400/nlink1。完整namespace拒外来/多余final项、任意role/index/越界名、symlink/hardlink；rootFD不能替代G3部署和ACL策略，组件不声称验证ACL。

每声明item在同目录新OEXCL temp完整写入、0400/file fsync/close、独立双open hash/bytes读回之后，无覆盖link final；parent fsync后仅成功current-temp unlink，再parent fsync及final双open。全部items先于origin.json，origin先于proof.f，三个种类均同规则。相同完整bundle的显式新put重新执行自己的temp/file/既有final file+parent屏障与关闭/读回，才返EQUAL_CANDIDATE_DURABLE；初次才CREATED_CANDIDATE_DURABLE。已有不同F/origin/material冲突，不改首件；preexisting partial不自动补完，不删除旧temp/重绑或重试。成功对象在全部owned目录屏障/关闭后才构造。

readonly零mkdir/fsync/unlink/link/write/chmod/repair/reput。ORIGIN→canonical声明items→PROOF真实两次独立open，每次named/held/read-after/named-after完整无损stat9、长度/hash一致，最后再核目录/namespace绑定。将actual origin_manifest_bytes和14条端点+12项事实传S0a完整同包coherence，只返COMPLETE_BYTES_OBSERVED/historical_completion UNKNOWN，不推断过去屏障/ACK或新增seal。

允许失败temp只精确 .<合法finalleaf>.tmp-<32lowerhex>，仅lstat regular/owner/privacy/有界名字，不读取旧temp内容、不当source或清理。final nlink2仍INCOMPLETE；全named包完整不因旁边合法独立temp存在变成历史成功或被强制清理。原异常/errno/phase/relative name/实际已得named观察和有序secondary显式保留；每ownedFD独立close，EIO原对象不被ENOSPC/EBADF覆盖。

## 真实验证、来源和协调

首次final唯一session56959由原owner真实poll terminal0：strict55311/0，Ruff55318/0，pytest55320/0=47tests/0fail/0error/0skip，coverage55377/0。strict实际4文件/error0/warning0；Ruff仅E9/F63/F7/F82；完整生产文件line303/313=96.80511182108626%、branch91/112=81.25%、excluded0。不是把combined92.7059%当line，也不宣称全覆盖；10 missing lines和21 missing branches原JSON保留。

terminal原件SHA 4ead28e2c5d70955ff7d24c47bfa13497d4cb1494963f876a199454f32de00f2；coverage新OEXCL64耐久snapshot SHA 6e5473b2d6bcf7b57ae253dd6d348937e32e550c0a8fce5b7ae54bfaa55c135f；JUnit新snapshot SHA 59487476254a4b71e5d882e749ee7acd13fcae03a55c434e3d819d163130f9d1。不能把工具自产XML/JSON出生即当FD封印，原producer退出后host同步/稳定双读，再新64-beforebody/0444/双屏障snapshot；原始19输出全bytes、真实OS argv/env/PID/wait在validation SHA eabb35c7dd35307017768a36e927979f0cdc3c756ce3841d59dfac1fe2799d94。正式最终源码与test/controller首次OEXCL NOFOLLOW持续FD、实际64正文前、0444/file+parentfsync/独立双读，final后无热改/重启。

47个实际fixture均为/Users/wsk/workspace下指定dayu-o20-f-s0b-lbdz1f9t- fresh根，0700/UID501/GID20。child前先通过独立/bin/ls -lde记录实际PID/raw并要求无extended allow/deny，收据路径/stat9/pytest PID/case/COVERAGE_FILE封存，再核named/held身份并yield rootFD。s0b-fixture-index.json按actual pytest55320及final coverage路径精确关联47条，含ACL原始流与收据完整bytes，所有根/失败现场保留。测试receipt证明这次setup范围，不是Linux ACL/profile准入。Mac64只用于源码/证据；Linux F payload0400协议未加Mac flags要求。

定点覆盖完整put/同包replay、原origin-first/F-last、同F异origin/异F/job冲突、12件实际双open/只读零写、0/跨chunk材料和F cap±1、缺/半/非法origin/role/多项/权限/symlink/hardlink、合法保留temp/foreign temp拒、零/短/坏写、write/fsync/link/unlink/read/close失败、proof link后nlink2和unlink后第二屏障失败（后者完整readonly仍UNKNOWN）、原file EIO+file close ENOSPC+6目录close EBADF全部7 FD独立尝试、真实两线程同/异包竞争与读取期间移动K目录。组件竞争结果只保守成功或有界失败，不是服务并发/OS隔离接受。

工作稿历史保留：working1真实28pass但branch79.245<80，控制器实际exit1；working2/3 40pass；working4因测试类型误写s.OpaqueStoredCandidateV1（实际为c codec）产生9条strict诊断并停止，未抑制；working5 43pass；working6 47pass后接协调要求，不再创建workspace前缀；仅Wb收敛temp诊断名/receipt关联、单独静态54120=4/0。root明确释放后working7/session29695实际47pass（55139/55144/55145/55202全0），再物化并完成此唯一final，不迁移旧结果到新bytes。最初过时gap文书writer在解析阶段SyntaxError，未执行正文/创建报告；随后合同由acb9ff46明确，未留下伪接受。无任何旧raw覆盖。

## 保护与永久未证项

当前S0a源码和原Wfix四件、R3/R4 source共10个protected文件before/after fullstat9+flags/length/SHA逐项相同；原代码/报告/runtime/writer/map未写。未重跑444/3491，旧S0a已接受事实独立保留，不把47FS结果当旧pure suite重验。新README一条改动只在Wb允许范围。

G1原可信Host/A2/B2同会话交付、G2完整独立origin/历史closure/export ABI、G3实际Linux owner/root opener/ACL/部署profile均仍未实现/未准入。没有真实F服务/生产root/完整认证loader/PG/B1连接/SQL/socket/用户角色/VM/Clock/Dayu/peer资格、网络或真实资金；原peer自动拒绝STOP不重试/换路由替代。Host/Service层级与原canonicalF/12字段/271796/91B、原用户顺序/R8/C3保持。Mac自有POSIX测试及返回的候选DURABLE不证明真实部署、掉电介质特性或同UID恶意owner下不可变。后续由独审/controller接受本组件，再由原owner逐门解除真实来源/部署欠件；本作者停写，不自行进入S1/S2。

| 文件 | 实际SHA256 | bytes |
|---|---|---:|
| dayu/services/internal/o20_f_record_store.py | 45bc3a3c307d1c01631bad3e836b8c19f852b6bca489992402bb049679390e2d | 21993 |
| tests/services/test_o20_f_record_store.py | d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19 | 23137 |
| workspace/tmp/o20-f-s0b-20261122/s0b_validation_controller.py | 2e63d55368260307e4aa3d0fcacb1283acd341e42b93be80a75d9ef710169740 | 20826 |
| tests/README.md | fa41cebcda321d816d313610e863136479bd74809579b4eb3573fd711f538ba4 | 273106 |
