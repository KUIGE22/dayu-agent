# S4a body candidate 窄补充契约 v2

状态：PLAN candidate，待独立审查；不是实施授权或 S4a 完成声明。仅澄清 accepted v8 的 freeze_candidate / verify_candidate，不扩 public API、wire、DTO、capability registry，不实现 CAS、预算、record、metadata、recovery 或十 shape。

本轮仅修复 Root 采纳的 BP1/BP2；修复输入为 CONTROL `docs/reviews/fins-native-file-history-S4a-body-plan-fix-handoff-20261022-v1.json`，SHA256 `c4ebb776d9e796ab1e98394b8c37889eddec22809a84d739dc7ccce451ea1cf5`。v1 保持原样，状态矩阵和其它范围不变。BP1 补 operation 子目录在 operations 父目录中的名称耐久门及故障测试；BP2 精确沿用既有 `_merge_cleanup_error` 的控制流优先级与 identity/继续清理测试。修复落文不等于复审通过。

## 1. 输入与责任

- accepted v8：`/Users/wsk/workspace/dayu-agent/docs/reviews/fins-native-file-history-S4a-plan-v8-20261021.md`，SHA256 `5d174d83249f34ac3ad1a233b21a1582b98839082b9a02fc2c322a66a8434404`，尤其 §2/§4/§5/§6。
- CONTROL=`/Users/wsk/Documents/ChatGPT/投资agent`。accepted subset：`docs/reviews/fins-native-file-history-S4a-resume-subset-checkpoint-20261022-v1.json`，SHA256 `d78105a60e861048692f0ec045ab2c60c18992ffd2f6c2c2d3055b9674efc83d`。仅 codec/bootstrap/create/before scanner 与五项修复，A/B/Root open H/M/L=0/0/0，不外推为本契约已审。
- 暂停 handoff：CONTROL `docs/reviews/fins-native-file-history-S4a-body-candidate-handoff-20261022-v1.json`，SHA256 `5e90542be6a0222d6b34b093824f20bb096ec0eb3c970cf980d91eeadb8d5dc4`。Root 接受本补充后须另冻 handoff 才恢复写权限。
- 交叉真源：原仓库 `docs/reviews/fins-native-file-history-plan-v3.md` §2/§6/§8.1；`dayu/fins/domain/file_history.py` 的 NativeOperationState、NativeTargetState、NativeHistoryOperationV1；原仓库与隔离工作树 AGENTS 已读。

缺口真实存在：body 先于 PREPARED，因此 freeze 不能普遍要求 target 已登记；孤立 body 的 L/H 又不能证明恢复者持有原 intent。将本地字节检验、同实例成功创建后的幂等、真实 owner 的 stage 权限明确分开。S4a 实例锁和下面的私有记账均不证明真实 owner 存活，真实 guard 仍属 S4b。

## 2. 共用准入与 owner

保持 v8 两个签名与 None 返回，不返回 Path、bytes、intent、token 或发布许可。每次在本 store RLock 内 exact read_operation，以持久 policy_id/hash exact readback 原 P1，核同 repository/store/endpoint/region/bucket。历史本地 body 按 P1 max_object_bytes/max_read_chunk_bytes；不能用当前 P2 cap 改写旧 policy 或拒读合法旧 journal。P1/P2 更紧远端动作门和 retention 时间门属于 S4b。

operation_id 为 canonical 32 位 lower hex；target_id 为非 nil UUID；L 为 exact int（拒 bool），0 <= L <= 2^63-2 且不超 P1 object cap；H 为小写 64 hex。已登记 target 按 target_id 唯一查找，参数 L/H 分别精确等于 intent.byte_length/raw_sha256，否则 CONFLICT，零 body 写入。不由参数改写 intent，不用 target 数量或本地 hash 创造 authority。

唯一路径为固定 operations 根下 `<operation_id>/<target_uuid>.body`。逐级 nofollow、当前 UID、目录0700、regular 文件0600；fd 与目录链/名字重核 dev/ino，拒 symlink、外部 hardlink 和替换。新增目录仅 freeze 的创建分支建立。verify 零 mkdir/写/fsync/删除。create_directories=False 拒所有 freeze（包括幂等），允许 verify；poisoned store 拒两个入口，freeze 仍须关闭 source。

## 3. 准入矩阵

C=可创建不存在的最终 body；I=仅既有 body 与 source 完整逐字节幂等，绝不补建；V=只读检验，文件须存在并满足 L/H/EOF/close；R=拒绝；X=完整领域/codec 已非法，先拒 journal。未登记指请求的 target_id 不在 targets，不意味着 targets 全空。

| operation | targets_frozen | target | freeze | verify |
|---|---|---|---|---|
| OPEN | false | 未登记 | C；已存在仅 §4 的同实例成功证据可 I | V，允许 fresh 检验孤立 body |
| OPEN | false | PREPARED | I | V |
| OPEN | false | PUT_DISPATCHED | R | V，仅诊断 |
| OPEN | false | STAGED | R | V |
| OPEN | false | COPY_DISPATCHED / COPIED / READ_VERIFIED / RECORD_DURABLE | X | X |
| OPEN | true | 未登记 | R | R |
| OPEN | true | PREPARED / PUT_DISPATCHED | X | X |
| OPEN | true | STAGED | R | V |
| OPEN | true | COPY_DISPATCHED | R | V，仅诊断 |
| OPEN | true | COPIED / READ_VERIFIED / RECORD_DURABLE | R | R |
| HALTED / ABORTED | 任意合法值 | 未登记或任意合法 target | R | R |
| METADATA_COMMITTED / CLEANUP_PENDING / DONE | 任意合法值 | 未登记或任意合法 target | R | R |

所有 nullable/manifest/target-COMPLETE 不变量先由完整 codec 核验，不能局部查 target 绕过。ABORTED 已冻等也属 X。R 不读取 body；终态不因合法 cleanup absence 判坏。COPIED+ 已有独立持久 H/L，恢复不再要求原 body。终态法证读取不使用这两个候选入口，本 slice 不新增法证 API。

I 缺最终 body 即 NOT_FOUND，不从 caller source 修复。V 成功仅证明本地 bytes，不改 state、不登记 owner、不授权 stage/RPC。任一 target 含 PUT_DISPATCHED/COPY_DISPATCHED 时，整个 operation 的 freeze 均 R（优先于单 target 行），防止新 stage 绕开未知请求；V 不解除整个 operation 的未知结果阻断。这些入口不尝试写 HALTED/ABORTED。

## 4. 最小私有幂等证据及 orphan

仅为区分未登记目标的同实例成功创建和 fresh 接管，store 私有保存 C 成功项：(operation_id,target_id,P1 ID/hash,L/H,final dev/ino)。只在本次 source EOF/成功 close、temp flush/fsync/成功 close、no-replace 发布、目录 fsync/成功 close 全部完成后登记。不得从扫描、read_operation、verify、create_operation_once 幂等读取或 caller 标量补登记；无 public 导出、持久化或外部构造接口，不存第二份 intent，也不建 registry 框架。

未登记且 final 已存在，无此精确记账一律 CONFLICT。fresh store 即使 V 成功也不能 freeze 接管。具有记账仍须重读 OPEN 未冻、同 P1/L/H/dev/ino、未 poisoned，并重新对 source/final 有界逐字节比较、各自 EOF/成功 close、目录耐久后才 I 成功；记账不是跳过磁盘核验的缓存。registered PREPARED 的 I 则以 journal identity 与原 body exact 比较约束，不需要此记账。

记账只说明同 store 曾完整成功创建，不能证明真实 owner 仍活动。S4b 须将 store 绑定 active owner 生命周期，并在 freeze、PREPARED CAS、dispatch 前核真实 guard；lease 退出后不得拿残存 store 续 stage。fresh store 在 C 条件下写新来源 bytes 的能力本身不授予新增 intent 权限；尤其不得将已有 orphan bytes 用于重造 final_key、file_version_id、时间或业务位置。实际调用链限制属于 S4b，S4a 不声称以本地 C/I/V 排除所有错误内部 caller。

正例：同 store C 成功后尚未登记 target，在同一仍活动真实 owner 内可用新 source 做 I。反例：fresh V 后 I 必须冲突；相同 L/H/字节不代替原 intent/owner；失败未成功返回的孤立文件不得颁发记账；新建 store 不把不确定性变为续行证据。

## 5. EOF、关闭、幂等与故障

freeze 从入口即接管 owned_source，最外层 finally 覆盖非法参数、poisoned、只读配置、缺 operation/policy、状态拒绝、Exception 和 BaseException 取消。source 关闭恰尝试一次，不能在接管外提前 raise；已关闭/不可读源不能成功。每个已出生 fd/source 独立关闭，一个 close 失败也继续关闭其余资源。

按 P1 chunk cap 用 read(n) 分块，累计最多 L+1；短 chunk 不代表 EOF，空 bytes 才为 EOF。正好 L 后再读最多1字节确认 EOF，L=0 同样探针；多一字节立即失败，不继续 drain、不写超长内容。短读/错 H 失败；非 bytes 或返回多于请求的源拒绝。hash 增量计算，不全量缓存或 read(-1)。I 两条流逐字节比较且分别 exact L/H/EOF/close；须处理短块边界不同，用有限 chunk 对齐，不能仅比 hash 或假设块边界一致。

BP1：freeze 的 C/I 成功门须分别证明两层目录耐久。先以已核固定链的 operations fd 为锚：C 对 `<operation_id>` 执行相对 mkdir（已存在分支同样核验），再相对 nofollow 打开子目录 fd；I 只打开既有子目录，不补建。核 UID/0700/目录类型、父链身份，以及 operations 中子目录名称与已打开 fd 的 dev/ino 绑定。对持有 `<operation_id>` 名称的 operations 父目录 fd 执行 fsync 并成功 close，才通过这一层门；安全既有子目录也可能来自未 sync 的先前 mkdir，故 C/I 都不能以已存在跳过该门。此后保留已核子目录 fd 用于 body 操作，后续路径/父链重核仍须完成；有需要的重新打开须再次验证固定绑定。不得用子目录 fsync 替代 operations fsync，也不借下一 CAS 补本次 freeze 的承诺。verify 仍不 mkdir、不 fsync。

C 随后在已核子目录内安全建私有 temp →完整流写/flush/file fsync/成功 close，且 source 成功 close →核 temp 名称/fd inode →no-replace link →核 final/temp 固定别名 →body 所在子目录 fsync/成功 close。沿用 accepted owner temp 收尾：只清本调用已证明绑定的 temp，清后再次该子目录 fsync/close；任一步失败不成功。I 不新建 temp/final，内容及 source/final 关闭成功后同样须 body 子目录 fsync/成功 close。operations 父目录门、body 子目录门和全部资源成功关闭均先于返回及私有成功项登记。任一 mkdir/open/身份校验/fsync/close 失败须按下述规则继续关闭 source 和其它已出生资源、poison、保留已出生未定证据；不得颁发成功记账。

no-replace 竞争发现 final 已存在不自动获得未登记 I 权限，按 §4 拒绝。只允许本调用核定的 temp/final 同 inode 双名作为短暂 nlink=2，其余 hardlink 拒绝。未知旧 temp 保留；不以正确 H 接受外部 alias。

沿用固定 ABI：非法参数/结构/不安全路径 INVALID_RECORD，cap CAPACITY，缺 operation/policy/body NOT_FOUND（原 owner 更精确错误保持），状态/身份/既有 bytes 冲突 CONFLICT，只读/poisoned 用既有 MIGRATION_REQUIRED。原 NativeHistoryError 保留；普通候选 I/O 用 OUTCOME_UNKNOWN，不新增 enum/动态消息，不以该名称声称 RPC 已发生。L/H/EOF 内容不符用 INVALID_RECORD；既有 final 与 source 不同用 CONFLICT。

BP2：所有清理异常精确沿用 accepted subset 的 `_merge_cleanup_error(primary, cleanup)`，逐个合并并继续清理；不新造异常框架。控制流包括 asyncio.CancelledError、KeyboardInterrupt、SystemExit、GeneratorExit，保持原异常对象 identity，普通 I/O 包装不得捕获并转换这些控制流。

| 合并时 primary | 当前 cleanup | 保留并最终传播的对象 |
|---|---|---|
| 已有控制流 | 普通错误或另一控制流 | 原 primary 控制流对象 |
| 已有普通错误 | 控制流 | 原 cleanup 控制流对象 |
| 已有普通错误 | 普通错误 | 原 primary 普通错误对象 |
| None | 任意 cleanup 错误 | 原 cleanup 错误对象 |

因此无初始主错但第一次 cleanup 是普通错误、后续 cleanup 是控制流时，后者仍按第二行成为最终对象；多个 cleanup 控制流选择首个，之后均保留它。已存在主控制流永远优先。每次合并沿用既有 helper 的不确定关闭标记；传播控制流不能跳过剩余已出生资源的关闭，不能用提前 raise/finally 覆盖已选对象。candidate I/O、内容/路径身份失败或关闭失败均 poison 本实例，私有项再不能使用；纯参数/状态预检拒绝且 source 成功 close 不必 poison。verify I/O 失败亦 poison，不写 journal。未定 temp/final/body 保留，不删唯一证据，不宣称 durable/HALTED 已落盘。所有 failure/cancellation 阻止当前调用后续 dispatch；S4b 负责消费该结果，不能把候选失败捕获后继续 RPC。

## 6. 后续 CAS/recovery 责任

两入口不增加 target、不改 operation state、targets_frozen、manifest、read_attempts。下一 CAS slice 新增 PREPARED 前必须重核 body 耐久、原完整 intent/P1、canonical expected 与调用链约束；V、私有项、target 数量或 hash 均不能独立发行 PREPARED。只有同一仍活动真实 owner 持原 intent 可续本 stage；fresh recovery 不凭 orphan 重造 intent。

fresh recovery 仍按 v8：未冻无未知 dispatch 可 ABORTED，证据不明 HALTED；dispatch-only 不重发；已冻已知阶段只按原版本证据继续。COPIED+ 不要求原 body；若后续候选计算有额外本地读取需求，另冻其 stage reader 契约，不放宽本入口作隐式权限。已提交和终态不调用这两个 API 当完整性门。真实 guard、跨进程线性化、旧 owner 退出、SDK 结果绑定、当前 retention 门仍归 S4b。

## 7. 下次实施必测正反例

1. 矩阵每行，非法冻结组合用非法 wire 证 codec 先拒；合法 COPIED/READ_VERIFIED/RECORD_DURABLE fixture 满足持久配对，不能用非法 fixture 代替状态测试。所有终态请求零 body 创建/读取且 source close。
2. 空/非空 C；同实例未登记 I；fresh readonly V 零写/mkdir/fsync；fresh V 后 freeze 冲突；PREPARED I exact，缺 final 不修复，L/H 参数错配；其它 target dispatch 阻断 C/I。
3. STAGED 未冻/已冻 V；PUT/COPY_DISPATCHED V 成功仍零状态变更/私有登记；COPIED+、committed 合法无 body 不影响 read_operation，candidate API R。
4. L-1/L+1/H mismatch、空源额外 byte、EOF probe 错误、非 bytes/oversized read、不同短块边界 I、无界 read/全量缓存禁止；冲突旧 final 原样保留。
5. BP2：所有预检拒绝/错误/取消的 source 恰一次 close。对四种控制流分别测试 ordinary primary + source.close control、ordinary primary + final/body目录/operations目录 fd close control、primary control + ordinary cleanup、primary control + 不同 control cleanup、无 primary + ordinary/control cleanup，以及先 ordinary cleanup 后两个不同 control cleanup；逐项断言最终对象 identity、首个 control 规则、剩余资源仍全部尝试关闭、poison、零成功项/零 dispatch。source close 在 link 前失败不得 link；若 final/目录 close 在 link 后失败，保留已出生证据，不能倒称零 link，但仍不得成功。
6. BP1：新增子目录 mkdir、operations 父目录 open/fsync/close、子目录 open/UID/mode/devino 和父链替换故障；新建及安全已存在子目录各测，C/I 都不得跳过 operations 父目录门。记录 fsync 对象 dev/ino 与 close 的顺序，证明 operations 父目录和 body 子目录的 fsync/成功 close 均在返回/记账之前；verify 始终零 mkdir/fsync。继续覆盖 temp create/write/flush/fsync/close、link、body 子目录 open/fsync/close、cleanup 后 sync 故障；每窗不发成功项、不报 durable，source 恰一次 close、其它已出生资源继续关闭、poison 后双入口拒绝、未定证据保留。fresh V 只能诊断，不恢复 freeze 资格。
7. symlink/hardlink/权限/UID/链替换、temp/final inode 绑定、合法 owner 双名与未知 temp 保留。旧 P1 在更紧 P2 下本地 V 仍按 P1，不声称远端可续。
8. 原64测试、exact2 Pyright/Black/Ruff、完整新增模块 statement+branch >=80% 无 exclusions 和 handoff 原验证门，留下一实施 gate；本规划未运行产品测试。

## 8. 阻塞和交付

上述保守决策解决 admission gap，无需用户另选。仍须 A/B/Root 独立审查与下一 handoff；本文件不自报 open H/M/L=0。S4b 真实 owner/guard 缺失阻塞生产接线，不阻塞未激活 primitive 的局部实施。唯一新增此文档，不改源码/测试/父计划/checkpoint，不运行 SDK/网络/产品测试，不 commit。
